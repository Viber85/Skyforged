/* Exact map and first-use reference equivalence against original path. */
#include "rsx_vertex_compact.c"
#include <assert.h>

static void compare(rsx_vertex_remap* a,rsx_vertex_remap* b,const rsx_vertex_ref* input,u32 count)
{
    rsx_vertex_ref left[512],right[512];
    u32 na=0,nb=0;
    assert(count<=512);
    memcpy(left,input,count*sizeof(*left));
    memcpy(right,input,count*sizeof(*right));
    sky_remap_enabled=0;
    assert(rsx_vertex_remap_build(a,left,count,&na));
    sky_remap_enabled=1;
    assert(rsx_vertex_remap_build(b,right,count,&nb));
    assert(na==nb);
    assert(!memcmp(left,right,na*sizeof(*left)));
    for (u32 i=0;i<count;++i) {
        u32 x=rsx_vertex_remap_index(a,i),y=rsx_vertex_remap_index(b,i);
        assert(x==y && y<nb);
        assert(right[y].vertex_id==input[i].vertex_id);
        assert(right[y].base_index==input[i].base_index);
    }
}
int main(void)
{
    rsx_vertex_remap a={0},b={0};
    rsx_vertex_ref refs[512];
    u32 rng=0x9e3779b9u;
    compare(&a,&b,refs,0);
    /* Identity first, with no hash allocation at all. */
    for (u32 i=0;i<512;++i) refs[i]=(rsx_vertex_ref){100u+3u*i,17};
    compare(&a,&b,refs,512);
    assert(!b.slots && !b.slot_capacity);
    for (u32 i=0;i<512;++i) refs[i]=(rsx_vertex_ref){UINT_MAX-31u+(i*7u%32u),9};
    compare(&a,&b,refs,512);
    assert(b.slots);
    a.generation=b.generation=UINT_MAX;
    compare(&a,&b,refs,511);
    for (u32 round=0;round<3000;++round) {
        u32 n=1u+(round*71u%512u),mode=round%8u;
        for (u32 i=0;i<n;++i) {
            rng=rng*1664525u+1013904223u;
            u32 id,base=3;
            switch(mode) {
            case 0:id=UINT_MAX-n+i;break;
            case 1:id=(rng>>16)%(n/3u+1u);break;
            case 2:id=rng;break;
            case 3:id=i%9u;base=i%3u;break;
            case 4:id=9u;break;
            case 5:id=n-i;break;
            case 6:id=(i&1u)?UINT_MAX:0;break;
            default:id=(rng>>16)%64u;base=rng&3u;break;
            }
            refs[i]=(rsx_vertex_ref){id,base};
        }
        compare(&a,&b,refs,n);
    }
    assert(sky_remap_identity && sky_remap_dense && sky_remap_hash);
    rsx_vertex_remap_destroy(&a);
    rsx_vertex_remap_destroy(&b);
    assert(!a.slots && !b.slots);
    puts("Vertex remap identity/dense/hash exact equivalence passed");
    return 0;
}
