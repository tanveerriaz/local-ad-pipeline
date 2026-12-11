# Driver notes

The stage commands are in the [README](../README.md#-commands). Run everything from the repo root.

## Screen tracking for overlays
track_screen.py finds the phone's bright screen in each frame of a shot (brightness + low saturation threshold, largest connected blob), measures its centre, size and tilt (PCA), smooths with a 5-frame median, and writes track.json (`python3 track_screen.py CLIP.mp4 OUT/track.json --bpm 96 --start-beat 8 --end-beat 12`) {fps, start_frame, keys:[{f, cx, cy, w, h, angle, bottom}]}.
In the overlay HTML, inline that JSON as window.TRACK and extend window.seek(t) so the screen-graphics container (.scr) is translated, rotated and scaled to the tracked screen; the contactless ripple is anchored at the tracked bottom of the screen (the phone-terminal contact point). Coordinates are in final-frame pixels (1080x1920), so track the clip after the same upscale/crop the finish step applies.
Put the fade-in/out animation on the outer positioned element only if it does not animate transform; a transform keyframe overrides the tracking transform.
