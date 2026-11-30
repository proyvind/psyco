#ifdef __aarch64__
#define PSYCO_CPU "aarch64"
#elif defined(__x86_64__)
#define PSYCO_CPU "x86_64"
#elif defined(__i386__)
#define PSYCO_CPU "i386"
#elif defined(__arm__)
#define PSYCO_CPU __ARM_ARCH >= 7 ? "armv7" : "armv6"
#elif defined(__sparc__)
#define PSYCO_CPU sizeof(void *) == 8 ? "sparc64" : "sparc"
#elif defined(__mips__)
#if defined(__MIPSEL__)
#define PSYCO_CPU (sizeof(void *) == 8 ? "mips64el" : "mipsel")
#elif defined(__MIPSEB__)
#define PSYCO_CPU (sizeof(void *) == 8 ? "mips64" : "mips")
#else
#error "Unknown MIPS target byte order"
#endif
#endif
