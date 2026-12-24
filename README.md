# photoframe-slideshow

A full-screen photo slideshow for Linux, made to run all day on a small or old device. It
can show a clock, a weather forecast and public transport departures over your photos, and
change them with hundreds of transitions.

It was made for [a Samsung tablet from 2014 that runs postmarketOS](https://github.com/readdeo91/postmarketos-samsung-milletlte)
as a photo frame.

## Install

It needs Python 3.11 or newer, GTK 3, PyGObject, pycairo, Pango and Pillow, and
`heif-dec` for iPhone photos. On Alpine Linux and postmarketOS:

```bash
sudo apk add python3 gtk+3.0 py3-gobject3 py3-cairo py3-pillow libheif-tools
```

Then download the slideshow and start it:

```bash
git clone https://github.com/readdeo91/photoframe-slideshow.git
```

```bash
photoframe-slideshow/photoframe-slideshow
```

Esc, `q` or a double click closes it.

For the transitions, also download the effects of [GL Transitions](https://gl-transitions.com)
(a 4.5 MB download):

```bash
photoframe-slideshow/get-effects.sh
```

## Settings

Copy [config.example.toml](config.example.toml) to
`~/.config/photoframe-slideshow/config.toml`. It explains every setting and holds the
defaults. Changes count from the next time the slideshow opens. A setting with a mistake
is reported and its default is used instead.

- **Photo time:** `minutes` in `[photos]`. The default is 5 minutes.
- **Widgets:** each one can be switched on or off in `[widgets]`:

  | Widget | Default | Shows |
  |---|---|---|
  | `clock` | on | Day, date and time, large at the top or small in the corner |
  | `weekdays` | on | The days of the week, with today marked |
  | `photo_date` | on | When the photo was taken |
  | `photo_place` | off | The town where the photo was taken. Needs a file, see below |
  | `weather` | off | The rest of today by the hour, and 7 days. Needs a `place` in `[weather]` |
  | `departures` | off | The next buses, trams and metros nearby, in Budapest. Needs a key |
  | `effect_name` | off | The name of the last transition |

- **Transitions:** `effects` in `[transitions]` takes `"none"` (the default), `"twelve"` (a
  chosen set) or `"all"`. `seconds` is how long one takes. See below.

### Transitions

`"twelve"` and `"all"` are drawn by the graphics chip. That needs:

- a desktop that uses Wayland
- a working OpenGL ES 2 driver
- the effects from `get-effects.sh`

Without Wayland or a driver, both settings use three simple transitions instead, which the
processor draws: `wipe`, `blinds` and `tiles`. The same happens if the chip fails while the
slideshow runs. Without the downloaded effects, photos change with a crossfade. The
slideshow prints which of these it uses, and why.

The effects play in random order, and each one comes once before any is repeated.

**Smooth on a slow chip.** The list [effects.tsv](photoframe/effects.tsv) was made by
running every effect on the Adreno 305 of a tablet from 2014, at 1280x800:

- **169 effects** are fast enough at full size.
- **307 effects** are drawn at a half to a sixth of the width and height and then enlarged,
  which is faster but softer. The sharp photo is blended in at the start and the end.
- **25 effects** are not used: 21 stayed below 12 pictures per second, 2 were too much for
  the chip and 2 need an extra picture. Two of the chosen twelve are also slower
  than that, but stay in: `WatercolorDissolve` (9) and `InkBleed` (just under 12).

On a faster chip you can change the number behind an effect to 1 to draw it at full size.

### More than one setup

`PHOTOFRAME_CONFIG` names another settings file, for example to have a demo next to the
everyday setup. The private `.env` is read from the folder of that file. Only one slideshow
runs at a time.

```bash
PHOTOFRAME_CONFIG=~/.config/photoframe-slideshow/demo.toml photoframe-slideshow/photoframe-slideshow
```

### Key for the departures

1. Request a key at [opendata.bkk.hu/keys](https://opendata.bkk.hu/keys). BKK has to
   approve it.
2. Copy [.env.example](.env.example) to `~/.config/photoframe-slideshow/.env` and fill in
   the key and the place. Keep this file private.

### Town where the photo was taken

`photo_place` shows the town next to the date, like "Taken 28 November 2026 · Vienna". It
works for photos with a GPS position and looks the town up on the device, without the
internet. The file with the towns is not part of this repository. Make it from a PostgreSQL
export of OpenStreetMap localities; [make-localities.py](make-localities.py) says which
columns it needs:

```bash
./make-localities.py osm_locality.sql ~/.local/share/photoframe-localities.db
```

Then set `photo_place = true` in `[widgets]`. `language` in `[photo_place]` is a code like
`"hu"` or `"de"`. A town without a name in that language is shown in English, and without an
English name as it is called there.

- **Finding the town:** inside the outline of a town, that one is used. Many have no outline
  in OpenStreetMap; then it is the nearest centre, where a big city reaches further than a
  village. Far from all of them, nothing is shown.
- **Prepared photos** keep the OpenStreetMap number of the town, not the exact position.
  Photos prepared earlier get it the next time the slideshow opens, if their original is
  still in `input_folder`. For HEIC, HEIF and AVIF photos, delete the prepared one instead.

### Large and iPhone photos

Set `input_folder` in `[photos]` and put them there. Each time the slideshow opens, it
scales them down and converts them where needed, into the folder `converted` next to your
other photos. The originals are never changed. If you delete an original, its converted
photo is removed too.

## Privacy

- **Weather:** the place you set is sent to Open-Meteo every 30 minutes.
- **Departures:** your place and key are sent to BKK once a minute, or as often as `seconds` in
  `[departures]` says.
- **Town of a photo:** looked up on the device, nothing is sent.
- With weather and departures off, nothing is sent anywhere.

## Development

```bash
python3 -m unittest
```

## Credits and license

- Transitions: [GL Transitions](https://gl-transitions.com) by many authors. They are
  downloaded, not part of this repository, and each file names its author and license
- Weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0, free for private use)
- Towns: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), ODbL 1.0
- Departures: data source [BKK Zrt.](https://opendata.bkk.hu), CC BY 4.0
- The large clock and the weekdays follow the look of the KDE widgets
  [Modern Clock](https://github.com/prayag2/kde_modernclock) by Prayag Jain and Petik by
  zayronxio. None of their code is used. For the same look, install the fonts Anurati,
  Poppins and Noto Sans.

The code is under the [MIT license](LICENSE).
