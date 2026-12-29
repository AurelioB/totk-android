/* Standalone probe for vk_depth_spv.h: probe <in.spv> <out.spv>. Prints the rewrite's result; writes
   out.spv only when the epilogue was neutralised; exits 1 when the module is refused. No GPU, no game files. */
#include <stdio.h>
#include "vk_depth_spv.h"

static int read_words(const char *path, uint32_t **out_words, size_t *out_count) {
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    if (fseek(f, 0, SEEK_END) != 0) { fclose(f); return -1; }
    long size = ftell(f);
    if (size < 20 || (size % 4) != 0 || fseek(f, 0, SEEK_SET) != 0) { fclose(f); return -1; }
    size_t count = (size_t)size / 4u;
    uint32_t *words = malloc((size_t)size);
    if (!words || fread(words, 4u, count, f) != count) { free(words); fclose(f); return -1; }
    if (fclose(f) != 0) { free(words); return -1; }
    *out_words = words;
    *out_count = count;
    return 0;
}

static int write_words(const char *path, const uint32_t *words, size_t count) {
    FILE *f = fopen(path, "wb");
    if (!f) return -1;
    size_t wrote = fwrite(words, 4u, count, f);
    int rc = fclose(f);
    return (wrote == count && rc == 0) ? 0 : -1;
}

int main(int argc, char **argv) {
    if (argc != 3) { fprintf(stderr, "usage: %s in.spv out.spv\n", argv[0]); return 2; }
    uint32_t *words = NULL;
    size_t count = 0;
    if (read_words(argv[1], &words, &count) != 0) return 2;
    uint32_t *before = malloc(count * sizeof *before);
    if (!before) { free(words); return 2; }
    memcpy(before, words, count * sizeof *before);
    int result = vk_spirv_strip_minus_w(words, count);
    if (result <= 0 && memcmp(words, before, count * sizeof *before) != 0) {
        fprintf(stderr, "the module was changed although the result is %d\n", result);
        free(words); free(before); return 3;
    }
    printf("result %d words %zu\n", result, count);
    if (result > 0 && write_words(argv[2], words, count) != 0) {
        free(words); free(before); return 2;
    }
    free(words); free(before);
    return result < 0 ? 1 : 0;
}
