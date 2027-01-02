/* SPDX-License-Identifier: MIT */
/* Check the three protected entries and cap the erase range. On a VM mismatch,
 * try to restore the staged settings to the first erased sector before refusing. */
typedef unsigned int u32;
typedef unsigned short u16;

/* Stock loader routines (R addresses, release build). */
extern void flash_read(u32 key, u32 addr, void *buf, u32 len, u32 off); /* 0x9320: SFC-scrambled read */
extern int dir_head_check(const void *entry);                           /* 0xAC4E: 0 = header CRC good */
extern int update_type_check(int *len);                                 /* 0xB9E8 */
extern u32 find_record(void);           /* 0xAEB4: the flash record's address (0: none); its 0x50 B at 0x1C304 */
extern void plain_read(void *buf, u32 addr, u32 len);                   /* 0xCEF2: plaintext read */
extern void flash_write(const void *buf, u32 addr, u32 len);            /* 0xD13C: program, page by page */

/* The layout record: {u32 vm_off; u32 vm_size; u16 hcrc_vm; u16 hcrc_prct; u16 hcrc_btif; u16 area_end >> 12;} */
extern const u32 d20b_layout[];

#define KEY        (*(volatile const u16 *)0x1B564) /* chipkey, as update_type_check loads it */
#define APP_DIR    (*(volatile const u32 *)0x1C004) /* app-directory address from the image's header */
#define IMG_END    (*(volatile const u32 *)0x1C03C) /* the image's flash.bin end, as the need-update exit reads it */
#define FLASH_BASE (*(volatile const u32 *)0xD48C)  /* the loader's flash base word */
#define REC_LOADER (*(volatile const u32 *)0x1C34C) /* the found record's +0x48: the loader copy's 0x20-B header */

#define REFUSE     0x1E                             /* another layout: host 0x8F */
#define TOO_LONG   0x1F                             /* the area would pass the layout's area end: host 0x90 */
#define VM_MAGIC   0x55AAAA55u
#define SECTOR     0x1000u
#define CHUNK      0x40u

static void vm_restore(u32 to, u32 vm_end)
{
    u32 b[CHUNK / 4];
    u32 rec = find_record();
    if (rec == 0 || rec + 0x100 == vm_end)
        return;
    u32 hdr = REC_LOADER;
    if (hdr >= rec)
        return;
    plain_read(b, hdr, 0x20);
    if (dir_head_check(b) != 0)
        return;
    u32 src = hdr + b[2];                     /* the header's +8: 0x20 + the packed loader's size */
    u32 n = rec + 0x100 - src;
    if (n - 4 > SECTOR - 4)                   /* 4 <= n <= 0x1000 (src past the end wraps) */
        return;
    plain_read(b, src, 4);
    if (b[0] != VM_MAGIC)
        return;
    for (u32 o = 0; o < SECTOR; o += CHUNK) {
        plain_read(b, to + o, CHUNK);
        for (u32 k = 0; k < CHUNK / 4; k++)
            if (b[k] != 0xFFFFFFFFu)
                return;
    }
    for (u32 o = 0; o < n; o += CHUNK) {
        u32 k = n - o < CHUNK ? n - o : CHUNK;
        plain_read(b, src + o, k);
        flash_write(b, to + o, k);
    }
}

int d20b_layout_check(int *len)
{
    u32 e[8];
    const u16 *rec = (const u16 *)(d20b_layout + 2);

    for (u32 i = 0; i < 3; i++) {
        u32 at = 0x40 + 0x20 * i;
        flash_read(KEY, APP_DIR + FLASH_BASE + at, e, 0x20, at);
        if (dir_head_check(e) == 0) {
            if ((u16)e[0] != rec[i] || (i == 0 && (e[1] != d20b_layout[0] || e[2] != d20b_layout[1]))) {
                if (i == 0)
                    vm_restore(e[1], e[1] + e[2]);
                return REFUSE;
            }
        }
    }
    if (FLASH_BASE + IMG_END > (u32)rec[3] << 12)
        return TOO_LONG;
    return update_type_check(len);
}
