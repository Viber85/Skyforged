"""Opt-in AVX2 SNORM16 stable-range prefix; unchanged scalar tail."""
import re
from spu_event_patch import once
PROFILE="snorm16-avx2-exact-v1"
SOURCE="libs/video/rsx_vertex_compact.c"
HELPER=r'''
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
#include <immintrin.h>
#include <stdio.h>
static _Thread_local int sky_snorm_enabled=-1;
static _Thread_local unsigned long long sky_snorm_v2,sky_snorm_v4,sky_snorm_calls;
static int sky_snorm_on(void)
{
    if (sky_snorm_enabled<0) {
        const char* opt=getenv("SKY_RSX_SNORM_SIMD");
        sky_snorm_enabled=0;
        if (opt && !strcmp(opt,"1")) {
            __builtin_cpu_init();
            sky_snorm_enabled=!!__builtin_cpu_supports("avx2");
            fprintf(stderr,"[sky-snorm] enabled=%d\n",sky_snorm_enabled);
        }
    }
    return sky_snorm_enabled;
}
/* Read precisely 4 or 8 bytes per vertex. Preserve arbitrary reference order. */
__attribute__((target("avx2"),noinline))
static u32 sky_snorm_prefix(const rsx_vertex_ref* refs,u32 count,
    const u8* base,u32 first,u32 span,u32 fstride,u32 n,
    u8* out,u32 stride,u32 slot)
{
    const u32 step=n==2?4u:2u;
    const __m128i shuffle=_mm_setr_epi8(1,0,3,2,5,4,7,6,9,8,11,10,13,12,15,14);
    const __m256 divisor=_mm256_set1_ps(32767.0f);
    const __m128 defaults=_mm_setr_ps(0.f,1.f,0.f,1.f);
    u32 i=0;
    for (;count-i>=step;i+=step) {
        const u8* src[4];
        for (u32 j=0;j<step;++j) {
            u32 element=(refs[i+j].vertex_id+refs[i+j].base_index)&0x000fffffu;
            if (element-first>span) goto done;
            src[j]=base+(u64)(element-first)*fstride;
        }
        __m128i raw;
        if (n==2) {
            u32 a,b,c,d;
            memcpy(&a,src[0],4); memcpy(&b,src[1],4);
            memcpy(&c,src[2],4); memcpy(&d,src[3],4);
            raw=_mm_setr_epi32((int)a,(int)b,(int)c,(int)d);
        } else {
            u64 a,b;
            memcpy(&a,src[0],8); memcpy(&b,src[1],8);
            raw=_mm_set_epi64x((long long)b,(long long)a);
        }
        __m256 values=_mm256_div_ps(_mm256_cvtepi32_ps(
            _mm256_cvtepi16_epi32(_mm_shuffle_epi8(raw,shuffle))),divisor);
        __m128 lo=_mm256_castps256_ps128(values),hi=_mm256_extractf128_ps(values,1);
        u8* dst=out+(size_t)i*stride+slot*16u;
        if (n==2) {
            _mm_storeu_ps((float*)dst,_mm_movelh_ps(lo,defaults));
            _mm_storeu_ps((float*)(dst+stride),_mm_movelh_ps(_mm_movehl_ps(lo,lo),defaults));
            _mm_storeu_ps((float*)(dst+2u*(size_t)stride),_mm_movelh_ps(hi,defaults));
            _mm_storeu_ps((float*)(dst+3u*(size_t)stride),_mm_movelh_ps(_mm_movehl_ps(hi,hi),defaults));
        } else {
            _mm_storeu_ps((float*)dst,lo);
            _mm_storeu_ps((float*)(dst+stride),hi);
        }
    }
done:
    return i;
}
static void sky_snorm_count(u32 n,u32 vertices)
{
    if (!vertices) return;
    if (n==2) sky_snorm_v2+=vertices; else sky_snorm_v4+=vertices;
    if ((sky_snorm_calls++ & 4095ull)==0)
        fprintf(stderr,"[sky-snorm] v2=%llu v4=%llu calls=%llu\n",
            sky_snorm_v2,sky_snorm_v4,sky_snorm_calls);
}
#endif
'''
def transform(src):
    src=once(src,"/* The stable-range loop for one attribute",HELPER+"\n/* The stable-range loop for one attribute")
    anchor="for (u32 i = 0; i < count; i++) {"
    start=src.index("#define RSX_FETCH_LOOP")
    end=src.index("int rsx_vertex_fetch_many",start)
    src=src[:start]+once(src[start:end],anchor,"for (u32 i = sky_first; i < count; i++) {")+src[end:]
    src=once(src,"        switch (type) {\n        case RSX_VTX_TYPE_FLOAT:\n            RSX_FETCH_LOOP",
                 "        u32 sky_first=0;\n        switch (type) {\n        case RSX_VTX_TYPE_FLOAT:\n            RSX_FETCH_LOOP")
    return once(src,"        case RSX_VTX_TYPE_SNORM16:\n            RSX_FETCH_LOOP",
        """        case RSX_VTX_TYPE_SNORM16:
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
            if (plain && (n==2 || n==4) && fetch->desc.size==n &&
                fetch->elem_size==n*2u && fetch->stable_last>=first &&
                count>=(n==2?4u:2u) && sky_snorm_on()) {
                sky_first=sky_snorm_prefix(refs,count,base,first,span,fstride,n,out,stride,slot);
                sky_snorm_count(n,sky_first);
            }
#endif
            RSX_FETCH_LOOP""")
def summarize(lines):
    enabled=None
    latest={}
    for line in lines:
        match=re.search(r"\[sky-snorm\] enabled=([01])",line)
        if match:
            enabled=bool(int(match[1]))
        match=re.search(r"\[sky-snorm\] v2=(\d+) v4=(\d+) calls=(\d+)",line)
        if match:
            latest=dict(zip(("v2","v4","calls"),map(int,match.groups())))
    if enabled is None and not latest:
        return {}
    return {"enabled":enabled,"observed":bool(latest),**latest,
            "note":"Last periodic cumulative counters, not exact final counts; v2/v4 count converted attribute elements."}
