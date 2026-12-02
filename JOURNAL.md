# Cat Cafeteria Monitor Development Journal

This journal chronicles the work done following the ROADMAP.md.

---

## Monday November 30, 2026

I chose some raw images with and without cats for embeddings. I used `sxiv`.

+ empty IR : 2026-11-27T*928.jpg

+ Kobeni:
  + drinking IR          : 2026-11-27T*8433.jpg - *8498.jpg
  + drinking COLOR LEFT  : 2026-11-28T*21472.jpg - *21499.jpg
  + eating   COLOR LEFT  : 2026-11-27T*9695.jpg - *9823.jpg
  + eating   IR LEFT     : 2026-11-27T*10485.jpg - *10637.jpg1
  + eating   COLOR RIGHT : 2026-11-28T*3663.jpg - *3815.jpg
+ Zena:
  + eating IR LEFT       : 2026-11-27T*11231.jpg - *11334.jpg
+ Tephra:
  + drinking COLOR       : 2026-11-28T*14964.jpg - *15020.jpg
  + drinking COLOR       : 2026-11-28T*15279.jpg - *15326.jpg
  + eating   COLOR RIGHT : 2026-11-27T*11697.jpg - *11770.jpg

I got started on image embedding with DINOv2. I did not try CLIP, because
CLIP is for text-to-image search and image-to-image search "by broad context"
according to Codex. DINOv2 is for image-to-image search, again according to
Codex.


## Sunday November 29, 2026

### Run YOLO26 on the captured frames

I wrote `phase_0/predict-frames.py`, which applies YOLO26s to the captured frames. YOLO26n is the smallest
YOLO model but it failed to detect the vase sometimes. YOLO26s is the next larger model. It always identifies
the vase, often as both a vase and a cup. As a bonus YOLO also crops identified images.

`predict_frames.py` writes metadata for each frame to a Parquet file. It works in batches of 250 frames, which
is the most my GPU memory can handle. One Parquet file is written per batch to the "metadata" directory.
This directory is a Parquet "dataset".

## Friday November 27, 2026 

### Enable RTSP on the Indoor Cam 2K in the eufy app and note the stream URL format and credentials.

I did not set a static IP address for the camera.

I enabled RTSP access to the camera from the Anker Eufy app under
**Device/General/Storage/NAS(RTSP)** for the device. I had to set it to
**Continuous Recording**. The link is shown in the app.

### Open the stream with `ffplay` or VLC, then from Python (OpenCV or PyAV). Check resolution, frame rate, and how the stream behaves when the camera switches to IR.

I installed `ffmpeg` for `ffplay`.

`ffplay` was able to display the stream:

```shell
ffplay rtsp://username:password@10.0.0.243/live0

```
Running like this puts the credentials in the shell history. Better
to use an environment variable:

```shell
export CAT_CAM_URL=rtsp://username:password@10.0.0.243/live0
ffplay ${CAT_CAM_URL}

```
If playback is unreliable try RTSP over TCP:
```shell
ffplay --rtsp_transport tcp ${CAT_CAM_URL} 
```

Next I wrote a short Python program using OpenCV to read the stream.
I did not check any details of stream behavior.

```python
import sys
import cv2


def capture_video():
    cat_cam_url = sys.argv[1]
    print(f'connecting to {cat_cam_url}')

    rtsp_capture = cv2.VideoCapture(
        cat_cam_url,
        cv2.CAP_FFMPEG,
        [
            cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 5000,
            cv2.CAP_PROP_READ_TIMEOUT_MSEC, 2000,
        ]
    )

    fps = rtsp_capture.get(cv2.CAP_PROP_FPS)
    pts_prop = getattr(cv2, "CAP_PROP_PTS", None)

    try:
        if not rtsp_capture.isOpened():
            raise RuntimeError('Could not open RTSP stream')
        print(f'fps: {fps}')
        #while True:
        for i in range(2 * int(fps)):
            ok, image = rtsp_capture.read()
            if not ok:
                print('not ok')
                break
            frame_i = i + 1
            if i == 0:
                print(f'frame {frame_i} has shape {image.shape}')
            if pts_prop is not None and fps > 0:
                timestamp_s = rtsp_capture.get(pts_prop) / fps
                print(f'frame {frame_i:>3} stream time: {timestamp_s:.2f}s')


    finally:
        rtsp_capture.release()
    

if __name__ == '__main__':
    capture_video()
    exit(0)
```

Here is the output:
```shell
❯ python read-stream.py $CAT_CAM_URL
connecting to rtsp://blah:blah@10.0.0.243/live0
fps: 15.0
frame 1 has shape (1080, 1920, 3)
frame   1 stream time: 0.00s
frame   2 stream time: 0.07s
frame   3 stream time: 0.13s
frame   4 stream time: 0.20s
frame   5 stream time: 0.27s
frame   6 stream time: 0.33s
frame   7 stream time: 0.40s
frame   8 stream time: 0.47s
frame   9 stream time: 0.53s
frame  10 stream time: 0.60s
frame  11 stream time: 0.67s
frame  12 stream time: 0.73s
frame  13 stream time: 0.80s
frame  14 stream time: 0.87s
frame  15 stream time: 0.93s
frame  16 stream time: 1.00s
frame  17 stream time: 1.07s
frame  18 stream time: 1.13s
frame  19 stream time: 1.20s
frame  20 stream time: 1.27s
frame  21 stream time: 1.33s
frame  22 stream time: 1.40s
frame  23 stream time: 1.47s
frame  24 stream time: 1.53s
frame  25 stream time: 1.60s
frame  26 stream time: 1.67s
frame  27 stream time: 1.73s
frame  28 stream time: 1.80s
frame  29 stream time: 1.87s
frame  30 stream time: 1.93s
```

I tried to set the frames per second by adding `?fps=5` to the URL but this is not
supported by the camera.

### Leave a script grabbing 1 fps for 24 h. Record how often the stream drops and how long reconnects take.

Codex wrote a script using ffmpeg. It is running.
I am skipping the second part for now.
