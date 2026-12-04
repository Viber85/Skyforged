/* Actual fetch-many equivalence and byte/descriptor/reference invalidation. */
#include "rsx_vertex_compact.c"
#include <assert.h>

enum { N=32, STRIDE=12, OUT=48 };
static void compare(rsx_vertex_fetch_plan* p,rsx_vertex_ref* refs)
{
    u8 a[N*OUT],b[N*OUT];
    sky_reuse_enabled=0;
    assert(rsx_vertex_fetch_many(p,refs,N,a));
    sky_reuse_enabled=1;
    assert(rsx_vertex_fetch_many(p,refs,N,b));
    assert(!memcmp(a,b,sizeof a));
}
int main(void)
{
    u8 raw[N*STRIDE],other[N*STRIDE];
    rsx_vertex_ref refs[N];
    rsx_vertex_fetch_plan p={0};
    for (u32 i=0;i<sizeof raw;++i) raw[i]=(u8)(i*13u+19u);
    memcpy(other,raw,sizeof raw);
    for (u32 i=0;i<N;++i) refs[i]=(rsx_vertex_ref){N-1-i,0};
    p.layout.count=3; p.layout.stride=OUT;
    p.layout.attrs[0]=0; p.layout.attrs[1]=1; p.layout.attrs[2]=3;
    p.attr[0].desc.type=RSX_VTX_TYPE_SNORM16;p.attr[0].desc.size=4;
    p.attr[0].elem_size=8;p.attr[0].stride=STRIDE;
    p.attr[0].stable_base=raw;p.attr[0].stable_last=N-1;
    p.attr[1].desc.type=RSX_VTX_TYPE_UNORM8;p.attr[1].desc.size=4;
    p.attr[1].elem_size=4;p.attr[1].stride=STRIDE;
    p.attr[1].stable_base=raw+8;p.attr[1].stable_last=N-1;
    p.attr[3].default_value[3]=1.f;
    compare(&p,refs); assert(sky_reuse_miss==1);
    compare(&p,refs); assert(sky_reuse_hit==1);
    raw[4]^=0x80; compare(&p,refs); assert(sky_reuse_miss==2);
    p.attr[0].stable_base=other;p.attr[1].stable_base=other+8;
    compare(&p,refs); assert(sky_reuse_miss==3);
    compare(&p,refs); assert(sky_reuse_hit==2);
    p.attr[3].default_value[0]=0.5f;compare(&p,refs);assert(sky_reuse_miss==4);
    p.attr[1].desc.type=RSX_VTX_TYPE_UINT8;compare(&p,refs);assert(sky_reuse_miss==5);
    rsx_vertex_ref tmp=refs[0];refs[0]=refs[1];refs[1]=tmp;
    compare(&p,refs);assert(sky_reuse_miss==6);
    compare(&p,refs);assert(sky_reuse_hit==3);
    p.attr[1].desc.frequency=2;compare(&p,refs);assert(sky_reuse_bypass==1);
    p.attr[1].desc.frequency=0;p.inline_data=other;
    compare(&p,refs);assert(sky_reuse_bypass==2);
    p.inline_data=NULL;
    sky_reuse_clear();assert(!sky_reuse_cache);
    compare(&p,refs);assert(sky_reuse_miss==7);
    sky_reuse_clear();
    puts("Vertex reuse exact output and invalidation passed");
    return 0;
}
