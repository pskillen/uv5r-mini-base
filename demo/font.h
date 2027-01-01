/* SPDX-License-Identifier: MIT */
/* Five rows of three bits, high row first. */
static const uint16_t digits[] = {
    075557,026227,071747,071717,055711,074717,074757,071111,075757,075717
};
static const uint16_t letters[] = {
    025755,065656,034443,065556,074647,074644,034553,055755,072227,
    011152,055655,044447,057755,075555,025552,065644,025573,065655,
    034217,072222,055557,055552,055775,055255,055222,071247
};
static uint16_t glyph(char c) {
    if (c>='A' && c<='Z') return letters[c-'A'];
    if (c>='0' && c<='9') return digits[c-'0'];
    if (c=='=') return 007070;
    if (c=='*') return 005250;
    if (c=='#') return 057575;
    if (c=='/') return 011244;
    return c=='-' ? 000700 : 0;
}
