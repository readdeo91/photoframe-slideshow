# photoframe-slideshow

A full-screen photo slideshow for Linux, made to run all day on a small or old device. It
can show a clock, a weather forecast and public transport departures over your photos.

It was made for [a Samsung tablet from 2014 that runs postmarketOS](https://github.com/readdeo91/postmarketos-samsung-milletlte)
as a photo frame.

## Status

This is a first version. What works and what does not:

| Part | State |
|---|---|
| Slideshow, photo time, all widgets | working |
| Preparing large and iPhone photos | working |
| Transitions between photos | **not implemented yet**: the setting is there, but photos change without one |
| Drawing with the graphics chip | not implemented yet, needed for the transitions |

The transitions will come from [GL Transitions](https://gl-transitions.com). They already
run in [the test version](https://github.com/readdeo91/postmarketos-samsung-milletlte/blob/main/docs/gpu.md)
of this slideshow for the tablet.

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
  | `weather` | off | The rest of today by the hour, and 7 days. Needs a `place` in `[weather]` |
  | `departures` | off | The next buses, trams and metros nearby, in Budapest. Needs a key |
  | `effect_name` | off | The name of the last transition |

- **Transitions:** `effects` in `[transitions]` will take `"none"`, `"twelve"` (a chosen
  set) or `"all"`. Only `"none"` works so far.

### Key for the departures

1. Request a key at [opendata.bkk.hu/keys](https://opendata.bkk.hu/keys). BKK has to
   approve it.
2. Copy [.env.example](.env.example) to `~/.config/photoframe-slideshow/.env` and fill in
   the key and the place. Keep this file private.

### Large and iPhone photos

Set `input_folder` in `[photos]` and put them there. Each time the slideshow opens, it
scales them down and converts them where needed, into the folder `converted` next to your
other photos. The originals are never changed. If you delete an original, its converted
photo is removed too.

## Privacy

- **Weather:** the place you set is sent to Open-Meteo every 30 minutes.
- **Departures:** your place and key are sent to BKK every 30 seconds.
- With both off, nothing is sent anywhere.

## Development

```bash
python3 -m unittest
```

## Credits and license

- Weather data by [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0, free for private use)
- Departures: data source [BKK Zrt.](https://opendata.bkk.hu), CC BY 4.0
- The large clock and the weekdays follow the look of the KDE widgets
  [Modern Clock](https://github.com/prayag2/kde_modernclock) by Prayag Jain and Petik by
  zayronxio. None of their code is used. For the same look, install the fonts Anurati,
  Poppins and Noto Sans.

The code is under the [MIT license](LICENSE).
