/* Compile with transformed pinned source and dead-section elimination. */
#include "rsx_vertex_compact.c"
#include <assert.h>
int main(void)
{
#if defined(__x86_64__) && (defined(__GNUC__) || defined(__clang__))
    __builtin_cpu_init();
    if (!__builtin_cpu_supports("avx2")) { fprintf(stderr,"AVX2 unavailable\n"); return 77; }
    enum { N=16, IN=13, OUT=48 };
    u8 data[N*IN], output[N*OUT];
    rsx_vertex_ref refs[N];
    for (u32 n=2;n<=4;n+=2) {
        for (u32 b=0;b<65536;b+=N*n) {
            memset(data,0,sizeof data);
            memset(output,0xcd,sizeof output);
            for (u32 i=0;i<N;i++) {
                refs[i].vertex_id=(N-1-i)+3;
                refs[i].base_index=7;
                for (u32 c=0;c<n;c++) {
                    u32 value=b+i*n+c;
                    data[i*IN+c*2]=(u8)(value>>8);
                    data[i*IN+c*2+1]=(u8)value;
                }
            }
            assert(sky_snorm_prefix(refs,N,data,10,N-1,IN,n,output,OUT,1)==N);
            for (u32 i=0;i<N;i++) {
                float expected[4];
                assert(rsx_vertex_decode_element(RSX_VTX_TYPE_SNORM16,n,data+(N-1-i)*IN,expected));
                assert(!memcmp(expected,output+i*OUT+16,16));
                for (u32 j=0;j<OUT;j++) if(j<16||j>=32) assert(output[i*OUT+j]==0xcd);
            }
        }
        memset(output,0xcd,sizeof output);
        assert(sky_snorm_prefix(refs,N-1,data,10,N-1,IN,n,output,OUT,1)==(n==2?12u:14u));
        refs[1].vertex_id=1000;
        memset(output,0xcd,sizeof output);
        assert(sky_snorm_prefix(refs,N,data,10,N-1,IN,n,output,OUT,1)==0);
        for (u32 j=0;j<sizeof output;j++) assert(output[j]==0xcd);
    }
    puts("SNORM16 AVX2 exact conversion passed");
#else
    return 77;
#endif
    return 0;
}
