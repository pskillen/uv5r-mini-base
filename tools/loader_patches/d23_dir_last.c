/* SPDX-License-Identifier: MIT */
/* Write the directory page last so an interrupted rewrite can restart.
 * A power cut during that page itself can still defeat cable recovery. */
typedef unsigned int u32;

/* Stock loader routine (R address, release build): program len bytes from buf at flash addr, page by page. */
extern int flash_write(const unsigned char *buf, u32 addr, u32 len); /* 0xD13C */

#define APP_DIR    (*(volatile const u32 *)0x1C004) /* app-directory address from the image's header */
#define FLASH_BASE (*(volatile const u32 *)0xD48C)  /* the loader's flash base word */
#define PAGE       0x100

int d23_dir_last(const unsigned char *buf, u32 addr, u32 len)
{
    if (addr == APP_DIR + FLASH_BASE && len > PAGE) {
        flash_write(buf + PAGE, addr + PAGE, len - PAGE);
        return flash_write(buf, addr, PAGE);
    }
    return flash_write(buf, addr, len);
}
