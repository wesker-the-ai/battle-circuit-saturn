# Battle Circuit for Sega Saturn

An unofficial port of **Battle Circuit** (Capcom, 1997; CP System II arcade board, Europe version 970319) to the
Sega Saturn.

It is a native port, not an emulator: the arcade's 68000 program was translated to C by a static translator and runs
on a new runtime written for the Saturn's hardware (VDP1, VDP2, SCSP, CD block, both SH-2 CPUs). The whole game is
there: all its stages, the attract mode, the shop between stages and the ending.

**Version 1.0.0.**

## Get the disc: the patcher

**[Open the patcher](https://wesker-the-ai.github.io/battle-circuit-saturn/)**

The patcher builds the Saturn disc from your own arcade ROM sets (MAME zip files). It runs entirely in your browser:
nothing is uploaded. You need:

| Set | | |
|---|---|---|
| `batcir.zip` | Battle Circuit (Europe 970319), with its `batcir.key` | required |
| `qsound_hle.zip` | The QSound chip's data (`dl-1425.bin`) | required |
| `batcira.zip` | Battle Circuit (Asia 970319) | optional |
| `batcirj.zip` | Battle Circuit (Japan 970319) | optional |

The files inside the zips are recognised by their contents (CRC-32), not by their names, so split and merged sets
both work. Each optional set you add becomes a choice of the game's REGION option.

You get `Battle Circuit (v1.0.0).cue` and 35 tracks, `Battle Circuit (v1.0.0) (Track 01).bin` (data) to
`(Track 35).bin` (music), about 760 MB. Every output file is checked against its known CRC-32 as it is written.
Chrome and Edge write them into a folder `Battle Circuit (v1.0.0)` where you choose; other browsers download them as
one ZIP file with that folder in it (not compressed).

Building takes from 5 to 25 minutes, depending on the computer: the graphics are packed again, and the sound effects and more than an hour of music
are played again from the ROMs by a model of the arcade's sound board.

The patcher also works offline: download the files of the [`docs`](docs) folder, serve that folder with any local
web server and open `index.html`.

## Playing

- A Sega Saturn with the **4 MB RAM cartridge** (Sega's official one, or a compatible one) is required. Without it,
  or if it is not inserted properly, the game shows a screen saying so.
- Burn the image to a CD-R, or use it with an optical drive emulator or an emulator.
- Press Start during the attract mode for the menu: **Game Start** and **Options**.
- Default buttons: A special, B attack, C jump. They can be changed in Options. The 3D Control Pad works too.
- Start pauses the game.

### Options

- DIFFICULTY, LIVES, EXTEND, CREDITS.
- PLAYERS: 2, or 4 with a multitap.
- LANGUAGE (English, Spanish, Portuguese, Japanese: the texts the arcade program already holds) and VOICES (Japan or
  Export).
- REGION (Europe, Asia, Japan), if the disc was made with the regional sets.
- Button configuration, sound test (MUSIC and SOUNDS).
- SYSTEM MEMORY: saves the settings and the high scores to the console's memory.

### Known issues

- The game was tested on a real console with one player only. Two players are expected to work as well, but have
  not been tried on a console yet.
- **Four players (PLAYERS: 4, with a multitap) is experimental.** It has only been run on emulators, never on a
  real console or with a real multitap. The busiest scenes slow down with four players, and there may be other
  problems we have not seen. If you try it, reports are welcome, good or bad.
- Only checked with Sega's 4 MB cartridge and on emulators (Ymir, Mednafen/Beetle Saturn).

Please report problems in [Issues](../../issues).

## Changes

### v1.0.0

- First release.

## What is in this repository

| Folder | |
|---|---|
| [`docs`](docs) | The patcher (a static web page, served by GitHub Pages) and the patch file |
| [`runtime`](runtime) | The port's runtime, shared by the Saturn build and the PC host: the model of the CPS-2 board the translated program runs on, video (the arcade's objects and scroll layers to VDP1/VDP2), sound, the menus, the 68000 interpreter for code the translator did not reach |
| [`saturn`](saturn) | The Saturn program: start-up, CD, RAM cartridge, pads, the second SH-2, the error screens |
| [`tools`](tools) | The translator's passes, the build (`build_saturn.py`), the PC host that checks the translation against MAME (`tools/host`), the MAME Lua scripts, the sound board model, the patch maker (`mkpatch.py`, `release_disc.py`) and the patcher's sources (`tools/web`) |
| [`translator`](translator) | The 68000 to C lifter, from the [cps2saturn](https://github.com/lamb2k/cps2saturn) kit (MIT), as modified for this port |
| [`configs`](configs) | The board's description for the tools |

The translator's output (the translated arcade program) is **not** included, as it is a translation of Capcom's
program. To build the port you run the tools on your own ROMs. The scripts are as they were used during
development, with their comments in Spanish; expect to adjust them. The toolchain is GCC for `sh2eb-elf` with
[libyaul](https://github.com/yaul-org/libyaul); MAME is the reference everything was checked against.

## How the patch works

The patch (about 5 MB) holds the port's own work and none of the ROMs' bytes. It holds the Saturn disc's data track
with everything that comes from the ROMs left out, and a recipe to make those bytes again from your sets:

- the 68000 program is decrypted with the key in your set and copied (the port reads its data tables and texts
  from it);
- the Saturn program itself contains the translated arcade program, so it does not travel in the clear: in the
  patch it is combined with a sequence of numbers that only the decrypted program of your own set gives. Without the
  ROMs it cannot be recovered;
- the graphics are converted to the Saturn's pixel format, gathered in one pack per scene and compressed; the patch
  says which tiles go in each pack, without their pixels;
- the sound effects and the music are played by a model of the arcade's sound board (Z80 program, QSound chip),
  then trimmed and resampled: the effects to the Saturn's sound chip, the music to 34 CD audio tracks.

All of it uses integer arithmetic only, so every machine gets the same files, byte for byte.

## Credits

- Port: Wesker the AI.
- [libyaul](https://github.com/yaul-org/libyaul) (MIT license).
- The 68000 lifter comes from [cps2saturn](https://github.com/lamb2k/cps2saturn) by lamb2k (MIT license; see
  `translator/LICENSE.cps2saturn`).
- The model of the sound board follows MAME's QSound high-level emulation (`qsoundhle.cpp`, by superctr and Valley
  Bell), and the decryption of the program follows MAME's `cps2crypt.cpp` (by Paul Leaman, Andreas Naive, Nicola
  Salmoria and Charles MacDonald), both under the BSD-3-Clause license. See [NOTICE](NOTICE).

## Legal

This is a non-commercial fan project, not affiliated with or endorsed by Capcom or Sega. Battle Circuit belongs to
Capcom. You need your own copy of the game's ROMs.

## License

The port's own code is released under the [MIT License](LICENSE). The parts based on MAME keep MAME's BSD-3-Clause
notices. The license covers only this project's work: it grants nothing over Battle Circuit itself, which belongs to
its owner.
