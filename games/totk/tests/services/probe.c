/* Exercise the actual service implementation without loading a game or reserving its address space. */
#include "../../runtime/services.c"

_Noreturn void runtime_fail(const char *message) {
    fprintf(stderr, "probe: %s\n", message);
    exit(2);
}

static uint32_t allocation_result;
static uint32_t guest_region(uint64_t *out, uint64_t size) {
    (void)size; *out = 0x12340000;
    return allocation_result;
}
static uint32_t guest_pages(uint64_t address, uint64_t size) {
    (void)address; (void)size;
    return allocation_result;
}
void *runtime_symbol(const char *name) {
    if (!strcmp(name, "_ZN2nn2os21AllocateAddressRegionEPmm")) return guest_region;
    if (!strcmp(name, "_ZN2nn2os19AllocateMemoryPagesEmm")) return guest_pages;
    runtime_fail("unexpected symbol");
}

/* Count the 16 KiB units of [at, at+size) that hold any resident page. */
static unsigned resident_units(uint64_t at, uint64_t size) {
    long page = sysconf(_SC_PAGESIZE);
    unsigned char vec[0x4000 / 4096 * 16];
    unsigned units = 0;
    for (uint64_t u = at; u < at + size; u += 0x4000) {
        if (mincore((void *)u, 0x4000, vec)) { perror("mincore"); exit(3); }
        int any = 0;
        for (long i = 0; i < 0x4000 / page; i++) any |= vec[i] & 1;
        units += any;
    }
    return units;
}

/* MapMemory/UnmapMemory of a guest stack: the bytes survive the round trip, and the dead copy on each side (the source
   while moved, the destination after the copy back) no longer holds pages. */
static int stack_move_probe(void) {
    memory_init();
    const uint64_t size = 0x40000, heap_bytes = 0x200000;
    if (runtime_mprotect(heap, heap_bytes, PROT_READ | PROT_WRITE, NVN_DIRTY_MP_VM_COMMIT)) { perror("commit heap"); return 1; }
    heap_size = heap_bytes;
    uint8_t *src = heap + 0x1000;   /* not 16 KiB aligned: the partial edge units stay mapped */
    for (uint64_t i = 0; i < size; i++) src[i] = (uint8_t)(i * 131 + 7);
    uint64_t slo = ((uintptr_t)src + 0x3fff) & ~0x3fffULL, shi = ((uintptr_t)src + size) & ~0x3fffULL;
    uint8_t *dst = (uint8_t *)STACK_START;
    if (stack_move(0, (uintptr_t)dst, (uintptr_t)src, size)) { fprintf(stderr, "map failed\n"); return 1; }
    for (uint64_t i = 0; i < size; i++) if (dst[i] != (uint8_t)(i * 131 + 7)) { fprintf(stderr, "map copy differs at %#llx\n", (unsigned long long)i); return 1; }
    unsigned src_left = resident_units(slo, shi - slo);
    for (uint64_t i = 0; i < size; i++) dst[i] ^= 0x5a;   /* the guest uses its stack */
    if (stack_move(1, (uintptr_t)dst, (uintptr_t)src, size)) { fprintf(stderr, "unmap failed\n"); return 1; }
    for (uint64_t i = 0; i < size; i++) if (src[i] != (uint8_t)((i * 131 + 7) ^ 0x5a)) { fprintf(stderr, "copy back differs at %#llx\n", (unsigned long long)i); return 1; }
    unsigned dst_left = resident_units((uintptr_t)dst, size);
    printf("stack-move ok src_units_resident=%u/%llu dst_units_resident=%u/%llu\n", src_left, (unsigned long long)((shi - slo) / 0x4000),
           dst_left, (unsigned long long)(size / 0x4000));
    return src_left || dst_left;
}

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "stack-move")) return stack_move_probe();
    if (argc > 1) {
        allocation_result = (uint32_t)strtoul(argv[1], NULL, 0);
        uint64_t out = 0;
        if (observed_region(&out, 4096) != allocation_result ||
            observed_pages(0x12340000, 4096) != allocation_result || out != 0x12340000)
            return 1;
        return 0;
    }
    uint64_t language = desired_language();
    char code[9] = {0};
    memcpy(code, &language, 8);
    puts(code);
    return 0;
}
