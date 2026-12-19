/* QUADRA's own standard CRC-32 (zlib/Ethernet/PNG variant: polynomial
 * 0xEDB88320 reflected, init 0xFFFFFFFF, final XOR 0xFFFFFFFF) --
 * written fresh rather than imported, since Embench-iot's own crc32
 * file carries a GPL-3.0-or-later header while this project has
 * otherwise stayed BSD-3-Clause/MIT. The algorithm itself is the
 * textbook/public CRC-32 definition, independently checkable against
 * Python's zlib.crc32(). */
#define LEN 1024

unsigned char buf[LEN];
unsigned int crc_result;

unsigned int crc32_compute(const unsigned char *buf, int len) {
    unsigned int crc = 0xFFFFFFFF;
    int i, j;
    for (i = 0; i < len; i++) {
        crc ^= (unsigned int)buf[i];
        for (j = 0; j < 8; j++) {
            if (crc & 1)
                crc = (crc >> 1) ^ 0xEDB88320;
            else
                crc = crc >> 1;
        }
    }
    return crc ^ 0xFFFFFFFF;
}

int bench(void) {
    int i;
    for (i = 0; i < LEN; i++) buf[i] = (unsigned char)i;
    crc_result = crc32_compute(buf, LEN);
    return 0;
}
