# SPDX-License-Identifier: MIT
"""Recompile one broken object at a time. No editing the source tree or normal binaries."""
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

# file, exact source, replacement, focused binary probe
CASES = {
    "erase": [
        ("flash","if (p[i]!=verify[i])","if (p[i]!=verify[i] && i==0)","Receiver.readback"),
        ("flash","a>=STAGE_MIN && a<VM_END && !(a&4095) && ","","Guards.boundaries"),
        ("update","for (unsigned a=at; a<VM_END;","for (unsigned a=0; a<VM_END;","Receiver.stage"),
    ],
    "receiver": [
        ("update","get32(p+12)==len","get32(p+12)>=len","Receiver.oversize_entry"),
        ("update","crc(record+2,0x4e)","crc(record+2,0x4c)","Receiver.stage"),
        ("update","retry<4","retry<3","Receiver.attempts"),
        ("update"," && pinned(stage+32)","","Receiver.loader_pin"),
        ("update","!matching_radio()","(matching_radio(),false)","Receiver.radio_match"),
        ("update","if (crc(p,n-2)==get16(p+n-2)) return p;","return p;","Receiver.frame_crc"),
    ],
    "clock": [
        ("flash","ticks+=low+(wraps<<16);","ticks+=low; (void)wraps;","Clock.gaps"),
        ("flash","wraps=diff>>10","wraps=diff>>11","Clock.gaps"),
        ("flash","return ticks;","return (uint16_t)ticks;","Clock.short"),
        ("flash","return ticks;","return (uint16_t)ticks;","Clock.healthy_spi"),
        ("board","start_clock(T1,0x39,now);","start_clock(T1,0x39,0); (void)now;","Clock.fallback_origin"),
        ("board","REG(T1)=BIT(14);","","Clock.fallback_origin"),
        ("board","settle(); /* distinguish","fallback(now); /* distinguish","Clock.identical_lows"),
        ("flash","return ticks;","return (uint16_t)ticks;","Clock.session"),
    ],
    "trust": [
        ("flash","companion_trusted=prove(fine);\n}","companion_trusted=true;\n}","Trust.startup"),
        ("flash","if (companion_trusted) wraps=diff>>10;","wraps=diff>>10;","Trust.late"),
        ("flash","previous_aux=predicted>=COMPANION_PERIOD ? aux : predicted;","previous_aux=aux;","Trust.drift"),
        ("flash","(diff&1023)>256 || ","","Trust.drift"),
        ("board","settle(); /* distinguish","(void)now; /* distinguish","Trust.frozen"),
        ("flash","unsigned wraps=0;","unsigned wraps=!companion_trusted;","Stuck.glitch"),
    ],
    "gap": [
        ("trial","elapsed<MINI_HZ; n++","elapsed<MINI_HZ/2; n++","Companion.gap"),
    ],
    "gap-degraded": [
        ("trial","hex(line+15,measured,8);","hex(line+15,elapsed,8); (void)measured;","Companion.ignored"),
    ],
    "trust-report": [
        ("trial",'companion_trusted ? "2MS T0Y" : "2MS T0N"','"2MS T0Y"',"Companion.late"),
    ],
    "clock-trial": [
        ("trial","i*2+j<9","i*2+j<10","ClockTrial.report"),
        ("trial","if (previous&BIT(CENTRE)) lcd_select_gpio(true);","lcd_select_gpio(true);","ClockTrial.report"),
    ],
    "report": [
        ("flash","return ticks;","return (uint16_t)ticks;","ClockTrial.report"),
    ],
    "stopwatch": [
        ("trial","now-began>=2*MINI_HZ","now-began>=MINI_HZ","ClockTrial.stopwatch"),
    ],
    "screen": [
        ("flash","return ticks;","return (uint16_t)ticks;","ClockTrial.cable_screen"),
    ],
    "trial": [
        ("trial","QUIET_MS=1500","QUIET_MS=900","host_mutes_text"),
        ("trial","quiet=TICKS;\n            pending=false;","quiet=TICKS;","host_mutes_text"),
    ],
    "recheck": [
        ("board","peripheral_fault || (_boot_chord", "(_boot_chord", "p33_stuck"),
        ("board","                peripheral_fault=true;", "", "feed_fault"),
        ("board","i<2048;", "i<BACKSTOP(1);", "frozen"),
        ("board","if ((n&4095)==4095) mini_watchdog();", "", "late_freeze"),
        ("update","if (mini_keys()!=(BIT(PTT_B)|BIT(MENU)))", "if (!(mini_keys()&(BIT(PTT_B)|BIT(MENU))))", "consent"),
        ("update","if (TICKS-start>=MS(2000)) return fresh();", "if (TICKS-start>=MS(20)) return fresh();", "consent"),
        ("update","art_status(DAMAGED,0);", "art_status(DAMAGED,0); if (!warning) return 0;", "consent"),
        ("update","arm();  /* no reply outstanding until the request goes out */", "", "accumulating"),
        ("update","if (i==6) pos=0;", "", "accumulating"),
        ("update",'UART(0) |= 0x1480;\n    __asm__ volatile("csync" ::: "memory");', "UART(0) |= 0x1480;", "latch_barrier"),
        ("update","if (!rx) { if (baud!=9600) open_uart(9600); }", "if (!rx) open_uart(9600);", "idle_9600"),
    ],
    "art": [
        ("art","if (input>=sizeof packed) return false;\n        unsigned v", "unsigned v","decoder_bounds"),
        ("art","if (input>=sizeof packed) return false;\n            distance", "distance","decoder_bounds"),
        ("art","if (input>=sizeof packed) return false;\n                n+=", "n+=","decoder_bounds"),
        ("art","if (v<16) return false;", "", "decoder_bounds"),
        ("art","!distance || ", "", "decoder_bounds"),
        ("art","distance>output || ", "", "decoder_bounds"),
        ("art"," || n>SIZE-output", "", "decoder_bounds"),
        ("art","runs==12", "runs==13", "stamp_bounds"),
        ("art"," || pos>TOTAL-13*128-4", "", "stamp_bounds"),
        ("art","if (advance>4) advance=4;", "if (advance>64) advance=64;", "redraw"),
        ("art","if (next<end) {", "if (next<end && progress==target) {", "redraw"),
        ("art","state=desired;", "state=desired; next=TOP*4;", "redraw"),
        ("art","state=desired;", "state=desired; end=(TOP+HEIGHT)*4;", "redraw"),
        ("art","art_pending=painting!=state || progress!=target;", "art_pending=painting!=state;", "redraw"),
        ("art","if (panel<0) return;", "", "panel_failure"),
        ("art","if (panel<0) disable();", "", "panel_failure"),
        ("art","    mini_light(false);", "", "panel_failure"),
        ("lcd","phase<2 ? 2 : 120", "2", "reset_waits"),
        ("update","if (!fetch(OTA+i,n,stage+i)) return false;\n        art_status(RECEIVING,i+n);",
         "art_status(RECEIVING,i+n);\n        if (!fetch(OTA+i,n,stage+i)) return false;", "rejected_progress"),
    ],
    "uart": [
        ("update","mini_poll();\n            if (mini_ticks()-start", "if (mini_ticks()-start","watchdog"),
        ("update","i<BACKSTOP(100);", "i<20;","tx"),
        ("update","i<BACKSTOP(100);", "i<1;","tx"),
        ("update","mini_poll();\n                    for (volatile unsigned j=", "for (volatile unsigned j=", "echo"),
        ("update","TICKS-start<MS(300)", "TICKS-start<MS(3)","echo"),
        ("update","if (UART(0)&(BIT(14)|BIT(11))) collect();", "", "echo"),
        ("update","get32(p+5)!=off", "((void)off,false)", "offset"),
        ("update","if (count>RXMAX)", "if (count>RXMAX+1)", "count_cap"),
        ("update","STREAMS=7", "STREAMS=1", "ring"),
        ("update","s->used-=keep;", "s->used=0;", "ring"),
        ("update","if (!want) start=mini_ticks();", "if (!want) return 0;", "silence"),
    ],
    "flash": [
        ("flash","if (id==last)", "if (id!=last)", "select"),
        ("flash","    OUT(port)=out;", "    (void)out;", "select"),
        ("flash","TICKS-start<MS(1000)", "TICKS-start<MS(1500)", "stuck_nor"),
        ("flash","if (!(sr&1))", "if (1)", "busy_and_flash_brackets"),
        ("flash","mini_watchdog();\n    suspend();", "suspend();", "busy_and_flash_brackets"),
        ("flash","resume();\n    mini_watchdog();", "resume();", "busy_and_flash_brackets"),
        ("flash","    RELEASE();\n    return good;", "    return good;", "busy_and_flash_brackets"),
        ("flash","DIR(port)=dir&~bit;", "", "busy_and_flash_brackets"),
        ("flash","REG(0x10f1a8)=6;\n    __asm__", "__asm__", "busy_and_flash_brackets"),
        ("flash","a>=STAGE_MIN && a<VM_END", "a>=VM_START && a<VM_END","boundaries"),
        ("flash","a<RECORD+RECORD_LEN && n<=RECORD+RECORD_LEN-a", "a<0x100000 && n<=0x100000-a","boundaries"),
        ("flash","mode==6 || mode==7", "mode==16","boundaries"),
        ("flash","TICKS-start>=MS(1)", "TICKS-start>=MS(2)", "spi_timeout"),
        ("update","if (!same(page,vm+i,n))", "if (false)", "sole_guards"),
        ("update","if ((page[j]&wanted)!=wanted)", "if (((void)wanted,false))", "sole_guards"),
        ("update","placement(used)!=at ||", "", "sole_guards"),
    ],
    "entry": [
        ("board","while (REG(0x1e3e08)&2)", "if (REG(0x1e3e08)&2)", "chord_record_and_gates"),
        ("board"," && !(IN(PC)&BIT(2))", "", "chord_record_and_gates"),
        ("board","for (unsigned i=0; i<RECORD_LEN;", "for (unsigned i=1; i<RECORD_LEN;", "chord_record_and_gates"),
        ("board","budget=BACKSTOP(1)", "budget=256", "watchdog"),
        ("board","    if (!install_pending) p33(0x20,0x80,0x40);", "    if (!peripheral_fault) p33(0x20,0x80,0x40);", "feed_fault"),
        ("update","&& valid(stage,32)", "", "inner_crc"),
        ("update","crc(stage+32,LOADER_SIZE)==get16(stage+2) &&", "", "inner_crc"),
    ],
    "exit": [
        ("update","    UART(0)=0x3400;\n    REG(0x1e1d00)=0x4000;", "", "exit"),
        ("update","!p33(0,0x80,12)", "!p33(0,0x80,28)", "exit"),
        ("update","0x101070+8*i", "0x101070+4*i", "exit"),
    ],
}


def probe(directory, test, trial, baseline=False):
    script,group=("hardware","Quiet") if trial else ("guards","Guards")
    if "." in test:
        group,test=test.split(".")
        script={"Guards":"linked", "Receiver":"receiver"}.get(group, "hardware" if trial else "clock")
    result=subprocess.run([sys.executable,"-B",f"tests/{script}.py",group+".test_"+test],
                          env=dict(os.environ,MUTANT_DIR=str(directory)),capture_output=True,text=True)
    if script in ("receiver","linked") and result.returncode and "FAIL:" not in result.stderr:
        raise RuntimeError(result.stderr)
    if baseline or "FAIL:" not in result.stderr and "ERROR:" not in result.stderr:
        if result.returncode:
            raise RuntimeError(result.stderr)
    return result.returncode!=0


def main(part, compiler, linker, copy, flags, *objects):
    begin=time.monotonic()
    out=Path("build/mutants")/part
    out.mkdir(parents=True,exist_ok=True)
    trial=part in ("trial","clock-trial","stopwatch","screen","report","gap","gap-degraded","trust-report")
    target="test-trial" if trial else "synthetic"
    placement=["--defsym=trial_base=0x1e40100","--defsym=trial_size=0x10000",
               "--defsym=trial_direct=1"] if trial else []
    checked=set()
    for index,(module,old,new,test) in enumerate(CASES[part],1):
        if test not in checked:
            probe("build",test,trial,baseline=True)
            checked.add(test)
        source=Path("demo" if module=="trial" else "src",module+".c").read_text()
        if source.count(old)!=1:
            raise RuntimeError("stale mutation: "+old)
        path=out/(module+".c")
        path.write_text(source.replace(old,new))
        obj=path.with_suffix(".program.o" if module=="trial" else ".o")
        original=obj.name
        extra=[]
        if module=="art":
            original,=[Path(x).name for x in objects if Path(x).name.startswith("art-")]
            extra=["-Ibuild",f'-DART_HEADER="{Path(original).stem}.h"']
        subprocess.run([compiler,*shlex.split(flags),*extra,"-c",path,"-o",obj],check=True)
        inputs=[obj if Path(x).name==original else x for x in objects]
        subprocess.run([linker,"-O0","--threads=1","--orphan-handling=error",*placement,"-T","src/mini.ld","-Map="+str(out/(target+".map")),
                        *inputs,"-o",out/(target+".elf")],check=True)
        subprocess.run([copy,"-O","binary",out/(target+".elf"),out/(target+".bin")],check=True)
        if not probe(out,test,trial):
            raise RuntimeError("survived: "+old)
        print(f"{part} {index}: killed {old.splitlines()[0].strip()} ({test})",flush=True)
    print(f"{part}: {len(CASES[part])} killed in {time.monotonic()-begin:.1f}s")


if __name__=="__main__":
    main(*sys.argv[1:])
