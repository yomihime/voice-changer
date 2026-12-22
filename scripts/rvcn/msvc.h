#include <immintrin.h>
#define __attribute__(x)
#define __builtin_prefetch(p,...) _mm_prefetch((const char*)(p), _MM_HINT_T0)
#define _cvtss_sh(x, m) ((unsigned short)_mm_cvtsi128_si32(_mm_cvtps_ph(_mm_set_ss(x), (m) & 7)))
#define _cvtsh_ss(x) _mm_cvtss_f32(_mm_cvtph_ps(_mm_cvtsi32_si128((unsigned short)(x))))
