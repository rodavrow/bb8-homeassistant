# Third-party notices and credits

This integration was written from scratch, with two MIT-licensed projects as
reference. Material derived from them keeps their copyright notices below.

## bb8-esphome, by Stephen Cross (scross01)

<https://github.com/scross01/bb8-esphome>

The BB-8 protocol facts used here were verified on real hardware by this ESPHome
component:

- BLE characteristic UUIDs and the unlock handshake
- packet framing and checksum, with golden packets from its host tests
- the command and async message layouts
- keep-alive and packet spacing
- battery voltage mapping

The mood timelines grew out of its motion-script design (which the 0.1.0 step
engine followed), and the mood player's one-run-at-a-time design, where manual
commands cancel the run, follows its script executor. The `droid_wake`,
`shimmy`, `rainbow_dance`, `panic_spin`, `figure_eight`, `patrol_circle`,
`droid_charge` and `motor_wiggle` moods are adapted from its example scripts.

```
MIT License

Copyright (c) 2026 Stephen Cross

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## sphero_r2d2_ble, by Stephen Rutkowski (FutureGUIs)

<https://github.com/FutureGUIs/sphero_r2d2_ble>

The Home Assistant connection pattern in `api.py` is adapted from this
integration:

- one lock around GATT work
- timeouts on every GATT call
- ignoring stale disconnect callbacks
- no reconnects after unload
- presence tracked apart from the connection
- status snapshots that never connect

Also adapted from it:

- the colour and brightness handling in the light entities
- the hardware-free test approach
- `scripts/check_repository.py`
- the CI workflow

**No R2-D2 protocol code is used.** That project's notices say its protocol
logic has unresolved provenance. BB-8 also uses a different protocol (Sphero v1).

```
MIT License

Copyright (c) 2026 Stephen Rutkowski (FutureGUIs)

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Sphero v1 protocol documentation

The `set_heading` command (`02 01`) follows the Sphero v1 API as documented by
the [gobot](https://github.com/hybridgroup/gobot) BB-8/Ollie driver (Apache 2.0)
and [spherov2](https://github.com/artificial-intelligence-class/spherov2.py) (MIT).
No code was copied from either project. This command is not yet verified on BB-8
and is sent only when "Experimental commands" is turned on.

## Trademarks

Sphero is a trademark of Sphero, Inc. BB-8 and Star Wars are trademarks of
Lucasfilm Ltd. This project is not affiliated with or endorsed by either
company. The names are used only to say which device it works with. The brand
icon is an original drawing.
