/* SPDX-License-Identifier: MIT */
#include "internal.h"

/* SHA-256 for the one accepted packed length. The transport CRC alone
 * cannot establish that the code handed to the factory loader is L2. */
static unsigned rot(unsigned x, unsigned n) { return (x>>n)|(x<<(32-n)); }
bool pinned(const byte *loader) {
    static const unsigned k[]={
        0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
        0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
        0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
        0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
        0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
        0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
        0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
        0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
    };
    static const unsigned want[]={
#ifdef SYNTHETIC_LOADER
        0x2287bf1d,0x9c6a66fa,0x9ca721fb,0xe23f36d0,0x3bece796,0xe1f62dae,0x54ad32c0,0xc0ead4ef
#else
        0x957bb486,0xbb1d8cb5,0xc971e366,0xcd5c45a6,0xda3c64fe,0x61120309,0x6b56bb79,0x9ab02372
#endif
    };
    unsigned state[]={0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,
                      0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
    _Static_assert(LOADER_SIZE%64==40, "single final block");
    for (unsigned off=0; off<LOADER_SIZE; off+=64) {
        unsigned w[64];
        for (unsigned i=0; i<16; i++) {
            unsigned j=off+4*i;
            w[i]=j<LOADER_SIZE ? ((unsigned)loader[j]<<24 | loader[j+1]<<16 |
                    loader[j+2]<<8 | loader[j+3]) :
                 j==LOADER_SIZE ? 0x80000000u : i==15 ? LOADER_SIZE*8 : 0;
        }
        for (unsigned i=16; i<64; i++) {
            unsigned x=w[i-15], y=w[i-2];
            w[i]=w[i-16]+(rot(x,7)^rot(x,18)^(x>>3))+w[i-7]+(rot(y,17)^rot(y,19)^(y>>10));
        }
        unsigned a=state[0],b=state[1],c=state[2],d=state[3];
        unsigned e=state[4],f=state[5],g=state[6],h=state[7];
        for (unsigned i=0; i<64; i++) {
            unsigned t=h+(rot(e,6)^rot(e,11)^rot(e,25))+((e&f)^(~e&g))+k[i]+w[i];
            unsigned u=(rot(a,2)^rot(a,13)^rot(a,22))+((a&b)^(b&c)^(a&c));
            h=g; g=f; f=e; e=d+t; d=c; c=b; b=a; a=t+u;
        }
        state[0]+=a; state[1]+=b; state[2]+=c; state[3]+=d;
        state[4]+=e; state[5]+=f; state[6]+=g; state[7]+=h;
        if (!(off&1023)) mini_poll();
    }
    for (unsigned i=0; i<8; i++) if (state[i]!=want[i]) return false;
    return true;
}
