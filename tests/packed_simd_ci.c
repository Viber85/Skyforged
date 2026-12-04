/* Compile with the pinned compact source after both overlays. */
#include "rsx_vertex_compact.c"
#include <assert.h>

int main(void)
{
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
    __builtin_cpu_init();
    if (!__builtin_cpu_supports("avx2")) return 77;
    enum { N=16, IN=9, OUT=48 };
    u8 raw[N*IN+1], output[N*OUT+1];
    u8* data=raw+1;
    u8* dst=output+1;
    rsx_vertex_ref refs[N];
    u32 types[]={RSX_VTX_TYPE_CMP32,RSX_VTX_TYPE_UINT8,RSX_VTX_TYPE_UNORM8};
    for (unsigned kind=0;kind<3;++kind) {
        u32 type=types[kind],n=kind==0?1u:4u;
        /* Cover each possible CMP component encoding, including every negative
         * extreme; independent lanes and many deterministic mixed words.
         * Cover all byte values in all four lanes. */
        for (u32 b=0;b<65536;b+=N) {
            memset(raw,0,sizeof raw);
            memset(output,0xcd,sizeof output);
            for (u32 i=0;i<N;++i) {
                u32 k=b+i;
                refs[i].vertex_id=N-1-i+3;
                refs[i].base_index=7;
                if (kind==0) {
                    u32 x=k&2047u,y=(k*521u+1024u)&2047u,z=(k*257u+512u)&1023u;
                    u32 word=x|(y<<11)|(z<<22);
                    for (u32 c=0;c<4;++c) data[i*IN+c]=(u8)(word>>(24-8*c));
                } else {
                    for (u32 c=0;c<4;++c) data[i*IN+c]=(u8)(k*(2*c+1)+73*c);
                }
            }
            assert(sky_packed_prefix(refs,N,data,10,N-1,IN,type,dst,OUT,1)==N);
            for (u32 i=0;i<N;++i) {
                float expected[4];
                assert(rsx_vertex_decode_element(type,n,data+(N-1-i)*IN,expected));
                assert(!memcmp(expected,dst+i*OUT+16,16));
                for (u32 j=0;j<OUT;++j) if(j<16||j>=32) assert(dst[i*OUT+j]==0xcd);
            }
            assert(output[0]==0xcd);
        }
        memset(output,0xcd,sizeof output);
        assert(sky_packed_prefix(refs,N-1,data,10,N-1,IN,type,dst,OUT,1)==N-2);
        for (u32 j=(N-2)*OUT;j<N*OUT;++j) assert(dst[j]==0xcd);
        refs[3].vertex_id=1000;
        memset(output,0xcd,sizeof output);
        assert(sky_packed_prefix(refs,N,data,10,N-1,IN,type,dst,OUT,1)==2);
        for (u32 j=2*OUT;j<N*OUT;++j) assert(dst[j]==0xcd);
    }
    puts("CMP32/UINT8/UNORM8 AVX2 exact conversion passed");
#else
    return 77;
#endif
    return 0;
}
