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
