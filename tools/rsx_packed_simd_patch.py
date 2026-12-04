"""Opt-in AVX2 for packed CMP32 and four-component byte attributes."""
import re
from spu_event_patch import once

PROFILE="cmp32-byte4-avx2-exact-v1"
SOURCE="libs/video/rsx_vertex_compact.c"

HELPER=r'''
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
/* The SNORM overlay supplies the guarded intrinsic and stdio includes.
 * These paths are opt-in independently and use the same scalar fallback. */
static _Thread_local int sky_packed_enabled=-1;
static _Thread_local unsigned long long sky_packed_cmp,sky_packed_uint,sky_packed_unorm,sky_packed_calls;
static int sky_packed_on(void)
{
    if (sky_packed_enabled<0) {
        const char* opt=getenv("SKY_RSX_PACKED_SIMD");
        sky_packed_enabled=0;
        if (opt && !strcmp(opt,"1")) {
            __builtin_cpu_init();
            sky_packed_enabled=!!__builtin_cpu_supports("avx2");
            fprintf(stderr,"[sky-packed] enabled=%d\n",sky_packed_enabled);
        }
    }
    return sky_packed_enabled;
}
/* Two independent 4-byte elements. Never read a wider guest range.
 * The caller admits only stable ordinary references with exact element size. */
__attribute__((target("avx2"),noinline))
static u32 sky_packed_prefix(const rsx_vertex_ref* refs,u32 count,
    const u8* base,u32 first,u32 span,u32 fstride,u32 type,
    u8* out,u32 stride,u32 slot)
{
    const __m256i left=_mm256_setr_epi32(21,10,0,0,21,10,0,0);
    const __m256i right=_mm256_setr_epi32(21,21,22,0,21,21,22,0);
    const __m256 cmp_div=_mm256_setr_ps(1023.f,1023.f,511.f,1.f,1023.f,1023.f,511.f,1.f);
    const __m256 byte_div=_mm256_set1_ps(255.f);
    const __m256 ones=_mm256_set1_ps(1.f);
    u32 i=0;
    for (;count-i>=2u;i+=2u) {
        u32 a=(refs[i].vertex_id+refs[i].base_index)&0x000fffffu;
        u32 b=(refs[i+1].vertex_id+refs[i+1].base_index)&0x000fffffu;
        if (a-first>span || b-first>span) break;
        u32 wa,wb;
        memcpy(&wa,base+(u64)(a-first)*fstride,4);
        memcpy(&wb,base+(u64)(b-first)*fstride,4);
        __m256 result;
        if (type==RSX_VTX_TYPE_CMP32) {
            /* PS3 packed words are big endian. Sign-extend 11/11/10 bits.
             * Preserve the scalar decoder's unclamped negative extremes. */
            wa=__builtin_bswap32(wa); wb=__builtin_bswap32(wb);
            __m256i words=_mm256_setr_epi32((int)wa,(int)wa,(int)wa,0,
                                            (int)wb,(int)wb,(int)wb,0);
            __m256i xyz=_mm256_srav_epi32(_mm256_sllv_epi32(words,left),right);
            result=_mm256_blend_ps(_mm256_div_ps(_mm256_cvtepi32_ps(xyz),cmp_div),ones,0x88);
        } else {
            __m128i bytes=_mm_setr_epi32((int)wa,(int)wb,0,0);
            result=_mm256_cvtepi32_ps(_mm256_cvtepu8_epi32(bytes));
            if (type==RSX_VTX_TYPE_UNORM8)
                result=_mm256_div_ps(result,byte_div);
        }
        u8* dst=out+(size_t)i*stride+slot*16u;
        _mm_storeu_ps((float*)dst,_mm256_castps256_ps128(result));
        _mm_storeu_ps((float*)(dst+stride),_mm256_extractf128_ps(result,1));
    }
    return i;
}
static void sky_packed_count(u32 type,u32 vertices)
{
    if (!vertices) return;
    if (type==RSX_VTX_TYPE_CMP32) sky_packed_cmp+=vertices;
    else if (type==RSX_VTX_TYPE_UINT8) sky_packed_uint+=vertices;
    else sky_packed_unorm+=vertices;
    if ((sky_packed_calls++ & 4095ull)==0)
        fprintf(stderr,"[sky-packed] cmp=%llu uint=%llu unorm=%llu calls=%llu\n",
            sky_packed_cmp,sky_packed_uint,sky_packed_unorm,sky_packed_calls);
}
#endif
'''

def transform(src):
    # Apply only after the 0.0.90 SNORM overlay.
    if "static u32 sky_snorm_prefix" not in src:
        raise ValueError("SNORM overlay required")
    src=once(src,"/* The stable-range loop for one attribute",HELPER+"\n/* The stable-range loop for one attribute")
    anchor="        u32 sky_first=0;\n        switch (type) {"
    src=once(src,anchor,"""        u32 sky_first=0;
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
        if (plain && count>=2 && fetch->stable_last>=first && fetch->elem_size==4u &&
            ((type==RSX_VTX_TYPE_CMP32 && fetch->desc.size==1u) ||
             ((type==RSX_VTX_TYPE_UINT8 || type==RSX_VTX_TYPE_UNORM8) && fetch->desc.size==4u)) &&
            sky_packed_on()) {
            sky_first=sky_packed_prefix(refs,count,base,first,span,fstride,type,out,stride,slot);
            sky_packed_count(type,sky_first);
        }
#endif
        switch (type) {""")
    # The CMP32 fallback is a different loop from the byte formats.
    # Preserve the original scalar resolver, beginning at the unconverted tail.
    return once(src,"default:   /* RSX_VTX_TYPE_CMP32: one packed word, whatever the size */\n            for (u32 i = 0;",
                    "default:   /* RSX_VTX_TYPE_CMP32: one packed word, whatever the size */\n            for (u32 i = sky_first;")

def summarize(lines):
    enabled=None
    latest={}
    for line in lines:
        match=re.search(r"\[sky-packed\] enabled=([01])",line)
        if match:
            enabled=bool(int(match[1]))
        match=re.search(r"\[sky-packed\] cmp=(\d+) uint=(\d+) unorm=(\d+) calls=(\d+)",line)
        if match:
            latest=dict(zip(("cmp","uint","unorm","calls"),map(int,match.groups())))
    if enabled is None and not latest:
        return {}
    return {"enabled":enabled,"observed":bool(latest),**latest,
            "note":"Last periodic cumulative counters, not exact final counts; counts are converted attribute elements."}
