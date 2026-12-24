# Credits

Code in this repository is under the MIT licence (see `LICENSE`). The pictures are not. Each clip keeps the licence it arrived with. The 24-second demo is a cut of three of them and was not used to train the VMAF model.

## Demo title

| Clip | Role | Licence |
|---|---|---|
| Akiyo | Talking head | Xiph derf test sequence |
| Jellyfish | High detail | jell.yfish.us test media |
| Sintel trailer | Action | Blender Foundation, CC BY |

## Training clips

Taken from `data/complexity/sources.json`. These are the sequences the offline model saw. The demo clips above were held out.

| Clip | Native | Licence |
|---|---|---|
| FourPeople, Johnny, KristenAndSara | 1280×720 | Xiph derf, marked public domain |
| vidyo1, vidyo3, vidyo4 | 1280×720 | Xiph derf, marked public domain |
| mobcal, parkrun, shields | 1280×720 | SVT: free to distribute; use limited to developing, testing and presenting technology standards |
| stockholm | 1280×720 | SVT, same limit |
| ducks_take_off, in_to_tree, old_town_cross, park_joy | 1280×720 | SVT, same limit |
| blue_sky, pedestrian_area, riverbed, rush_hour, station2, sunflower, tractor | 1920×1080, scaled to 720p for the labels | TUM readme: no restrictions |

dash.js is included as `web/dash.all.min.js`. Its licence is in `web/dash.all.min.js.LICENSE.txt`.
