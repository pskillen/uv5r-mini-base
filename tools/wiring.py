# SPDX-License-Identifier: MIT
"""Stricter wiring for the owner's stock board harness. No emulator checkout edits."""

PA13, PD3 = 13, 0x33


def banked(p):
    # Keep the owner's byte operations and observers. Use the next 256 slots
    # for bank 1 and drive D/C only from its OUT register.
    assert not p.native
    if 0x99 in p.watchers:
        p.watchers[0x199]=p.watchers.pop(0x99)
    send,read,write=p._byte,p.read,p.write
    p.bank=None
    p.busy=False
    p.polls=0

    def byte(v):
        if not p.frame:
            v |= p.bank
        send(v)

    def status(off,size):
        value=read(off,size)
        if off==8 and p.busy:
            p.busy-=1
            p.polls+=1
            if p.busy:
                return value|2
        return value

    def control(off,size,value):
        if off==8:
            if value&1:
                bank=(value>>8)&1
                if p.bank is not None and p.bank!=bank:
                    raise AssertionError("changed bank during P33 frame")
                # V0.27 leaves bit 4 set from the last byte, so opening a
                # frame with it still set does not send.
                opened=p.bank is None
                p.bank=bank
                if value&16 and not opened:
                    if p.busy:
                        raise AssertionError("P33 transfer while busy")
                    p.busy=2
            else:
                if value&256 or p.busy:
                    raise AssertionError("P33 bank or transfer left active")
                p.bank=None
        elif off==12 and p.busy:
            raise AssertionError("P33 byte overwritten while busy")
        write(off,size,value)

    p._byte,p.read,p.write=byte,status,control


def flash_select(gpio,nor,wiring):
    # Replace the PD3-only watcher. Leave every unrelated observer alone.
    gpio.watchers[PD3].remove(nor.cs)
    nor.wiring=wiring
    nor.probes=[]
    nor.pin=None
    for pin in (PA13,PD3):
        def edge(level,pin=pin):
            if not level:
                if pin in nor.wiring:
                    nor.pin=pin
                    nor.cs(0)
            elif nor.pin==pin:
                if nor.cmd and nor.cmd[0]==0x9f:
                    nor.probes.append(pin)
                nor.cs(1)
                nor.pin=None
        gpio.watch(pin,edge)
        port=pin>>4
        gpio.regs[port][0]|=1<<(pin&15)


def protection(h):
    """Require the stock lock for writes to all five protection groups."""
    debug=h._find(0x101044,4)[2]
    debug.stuck=None
    debug.changes=[]
    for dev,base,offsets in ((debug,0x101040,(0,0x30,0x34,0x38,0x3c)),
                             (h._find(0x101000,4)[2],0x101000,(0,)),
                             (h.core_regs,0x10f000,(0xd0,0xd8,0xdc,0xe0,0xe4))):
        def write(off,size,value,original=dev.write,base=base,offsets=offsets):
            if base+off==0x101044 and value==0xe7:
                if debug.stuck==debug.unlocked:
                    return
                debug.changes.append(("lock",1-debug.unlocked))
            elif off in offsets:
                if not debug.unlocked:
                    raise AssertionError("protection write outside lock")
                debug.changes.append((base+off,value))
            original(off,size,value)
        dev.write=write
    h.debug=debug
