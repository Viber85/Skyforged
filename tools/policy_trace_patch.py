"""Sample actual policy interpreter execution without changing guest semantics."""
from spu_event_patch import once

SOURCE = "runtime/spu/spu_interp.c"
PROFILE = "discovery-policy-v5"
DISCOVERY_HELPER = "/* Discovery is opt-in. Bounded TLS deduplication, one atomic line per new\n * (entry, PC, code signature), no per-instruction logging. */\n#include <string.h>\nstatic void sky_discovery_sample(const spu_context* ctx, uint32_t entry, uint32_t pc) {\n    typedef struct { uint32_t entry, pc; int image, used; uint8_t bytes[32]; } sky_seen;\n    static _Thread_local sky_seen seen[512];\n    static unsigned records;\n    if (__atomic_load_n(&records, __ATOMIC_RELAXED) >= 4096u) return;\n    if (entry > 0x3fff0u || pc > 0x3fff0u) return;\n    uint8_t sig[32];\n    memcpy(sig,ctx->ls+entry,16);\n    memcpy(sig+16,ctx->ls+pc,16);\n    unsigned h=(entry*2654435761u)^(pc*2246822519u)^(unsigned)ctx->image_id;\n    for (unsigned i=0;i<32;++i) h=(h^sig[i])*16777619u;\n    for (unsigned probe=0;probe<512;++probe) {\n        sky_seen* s=&seen[(h+probe)&511u];\n        if (s->used) {\n            if (s->entry==entry && s->pc==pc && s->image==ctx->image_id && !memcmp(s->bytes,sig,32)) return;\n            continue;\n        }\n        s->used=1; s->entry=entry; s->pc=pc; s->image=ctx->image_id;\n        memcpy(s->bytes,sig,32);\n        if (__atomic_fetch_add(&records,1,__ATOMIC_RELAXED)>=4096u) return;\n        char a[33],b[33];\n        static const char hex[]=\"0123456789ABCDEF\";\n        for (unsigned i=0;i<16;++i) {\n            a[2*i]=hex[sig[i]>>4]; a[2*i+1]=hex[sig[i]&15u];\n            b[2*i]=hex[sig[i+16]>>4]; b[2*i+1]=hex[sig[i+16]&15u];\n        }\n        a[32]=b[32]=0;\n        fprintf(stderr,\"[sky-discovery] img=%d entry=%05X pc=%05X entry_sig=%s pc_sig=%s\\n\",\n                ctx->image_id,entry,pc,a,b);\n        return;\n    }\n}\n"

def transform(src):
    anchor = "uint32_t spu_interp_run_until(spu_context* ctx, uint32_t start_lsa, uint32_t stop_lsa) {"
    src=once(src,anchor,DISCOVERY_HELPER+"\n"+anchor)
    src=once(src,
        "    uint64_t steps = 0;\n",
        """    uint64_t steps = 0;
    /* Thread-local, bounded sampling. Avoid upstream global unlocked counters. */
    static _Thread_local int sky_enabled = -1;
    static _Thread_local uint64_t sky_steps = 0;
    static _Thread_local uint64_t sky_previous = 0;
    static _Thread_local uint64_t sky_last_ms = 0;
    static _Thread_local unsigned sky_reports = 0;
    if (sky_enabled < 0) sky_enabled = getenv("SKY_POLICY_TRACE") != NULL;
    const int sky_sample = sky_enabled && ctx->image_id == 4;
    static _Thread_local int sky_discovery_enabled = -1;
    if (sky_discovery_enabled < 0) sky_discovery_enabled = getenv("SKY_SPU_DISCOVERY") != NULL;
""")
    src=once(src,"        steps++;\n        if (interp_stats_on()) interp_stats_step(ctx);",
        """        steps++;
        if (sky_discovery_enabled && (steps == 1 || (steps & 0xFFFFu) == 0))
            sky_discovery_sample(ctx,start_lsa & 0x3FFFCu,ctx->pc & 0x3FFFCu);
        if (sky_sample && sky_reports < 80 && (++sky_steps & 0x3FFFFu) == 0) {
            struct timespec ts;
            if (timespec_get(&ts, TIME_UTC) == TIME_UTC) {
                uint64_t now = (uint64_t)ts.tv_sec * 1000u + (uint64_t)ts.tv_nsec / 1000000u;
                if (!sky_last_ms || now < sky_last_ms) {
                    sky_last_ms = now;
                    sky_previous = sky_steps;
                } else if (now - sky_last_ms >= 2000u) {
                    const uint32_t pc = ctx->pc & 0x3FFFCu;
                    const uint8_t* b = ctx->ls + pc;
                    const uint32_t word = ((uint32_t)b[0]<<24)|((uint32_t)b[1]<<16)|((uint32_t)b[2]<<8)|b[3];
                    fprintf(stderr, "[sky-policy] image=%d pc=0x%05X word=%08X entry=0x%05X stop=0x%05X interval_steps=%llu interval_ms=%llu r0=%08X r1=%08X r3=%08X\\n",
                        ctx->image_id,pc,word,start_lsa,stop_lsa,
                        (unsigned long long)(sky_steps-sky_previous),
                        (unsigned long long)(now-sky_last_ms),
                        ctx->gpr[0]._u32[0],ctx->gpr[1]._u32[0],ctx->gpr[3]._u32[0]);
                    if (sky_reports < 40) {
                        unsigned ep = start_lsa & 0x3FFFCu;
                        const uint8_t* eb = ctx->ls + ep;
                        uint32_t ew = ((uint32_t)eb[0]<<24)|((uint32_t)eb[1]<<16)|((uint32_t)eb[2]<<8)|eb[3];
                        fprintf(stderr, "[sky-spu-origin] pc=0x%05X entry=0x%05X entry_word=%08X task=%d ovl=%d", pc, ep, ew, ctx->resident_task, ctx->resident_ovl);
                        for (unsigned slot=0; slot<4; ++slot)
                            if (ctx->resident_code[slot].image_id)
                                fprintf(stderr, " slot=%u,img=%d,ea=%08X,ls=%05X,size=%X,verify=%d", slot,ctx->resident_code[slot].image_id,ctx->resident_code[slot].source_ea,ctx->resident_code[slot].lsa,ctx->resident_code[slot].size,ctx->resident_code[slot].verify_state);
                        fprintf(stderr, " entry_bytes=");
                        for(unsigned k=0;k<16 && ep+k<0x40000u;k++) fprintf(stderr,"%02X",ctx->ls[ep+k]);
                        fputc(10,stderr);
                    }
                    sky_reports++;
                    sky_last_ms=now;
                    sky_previous=sky_steps;
                }
            }
        }
        if (interp_stats_on()) interp_stats_step(ctx);""")
    return src
