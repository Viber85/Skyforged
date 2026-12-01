"""Sample actual policy interpreter execution without changing guest semantics."""
from spu_event_patch import once

SOURCE = "runtime/spu/spu_interp.c"
PROFILE = "sampled-policy-interpreter-v1"
def transform(src):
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
""")
    src=once(src,"        steps++;\n        if (interp_stats_on()) interp_stats_step(ctx);",
        """        steps++;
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
                    sky_reports++;
                    sky_last_ms=now;
                    sky_previous=sky_steps;
                }
            }
        }
        if (interp_stats_on()) interp_stats_step(ctx);""".replace("\\\\n","\\n"))
    return src
