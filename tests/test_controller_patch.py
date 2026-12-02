import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import controller_patch

class ControllerPatchTests(unittest.TestCase):
    def test_pinned_hooks(self):
        src="""static void pad_poll_backend(void)
{
    pad_poll_sdl2();
#endif
    if (!s_host_state[0].connected) pad_poll_keyboard();
    pad_shutdown_backend();
    pad_unlock();
        SDL_SetHint(SDL_HINT_GAMECONTROLLER_USE_BUTTON_LABELS, "0");
            SDL_InitSubSystem(SDL_INIT_GAMECONTROLLER);
    const int n = SDL_NumJoysticks();   /* also refreshes sdl2-compat's index list */
        if (!SDL_IsGameController(idx)) continue;
"""
        out=controller_patch.transform(src)
        self.assertIn("sky_ev_poll();",out)
        self.assertIn("sky_pad_observe();",out)
        self.assertIn("EVIOCGKEY",out)
        self.assertIn("SDL unmapped joystick",out)
        self.assertIn("evdev controller connected",out)
        with self.assertRaises(ValueError):
            controller_patch.transform("wrong source")
