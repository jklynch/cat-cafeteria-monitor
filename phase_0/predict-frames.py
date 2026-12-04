import itertools
from pathlib import Path
from pprint import pprint
from uuid import uuid7

import numpy as np

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from ultralytics import YOLO


raw_frames_dir = Path("/run/media/jlynch/extradrive1/cat-cam/raw-frames")

working_dir = raw_frames_dir.parent

metadata_dir = working_dir / "metadata"
annotated_frames_dir = working_dir / "annotated-frames"
cropped_image_dir = working_dir / "cropped-images"


parquet_schema = pa.schema(
    [
        ("raw_image_path", pa.string()),
        ("annotated_image_path", pa.string()),
        ("cropped_image_path", pa.string()),
        ("label", pa.string()),
        ("confidence", pa.float32()),
        ("box", pa.list_(pa.float32(), 4)),
    ]
)


def print_first_n(xs, n):
    for i, x in enumerate(xs):
        if i > n:
            break
        print(f"{i + 1:>2}  {x}")


def predict_frames():
    metadata_dir.mkdir(exist_ok=True)
    annotated_frame_paths = set()
    if len(list(metadata_dir.glob("*.pq"))) > 0:
        metadata = ds.dataset(metadata_dir, format="parquet")
        print(f"reading {metadata}")
        annotated_frame_paths = set(
            metadata.to_table(columns=["annotated_image_path"])[
                "annotated_image_path"
            ].to_pylist()
        )
    print(f"found {len(annotated_frame_paths)} annotated frame paths")
    print_first_n(list(annotated_frame_paths), n=5)
    print()
    annotated_frame_fns = {Path(f).name for f in annotated_frame_paths}

    raw_frame_paths = sorted(raw_frames_dir.glob("*.jpg"))
    print(f"found {len(raw_frame_paths)} files in {raw_frames_dir}")
    # print the first 10 raw file names
    print_first_n(raw_frame_paths, n=5)
    print()

    unannotated_raw_frame_paths = [
        raw_frame_path
        for raw_frame_path in raw_frame_paths
        if raw_frame_path.name not in annotated_frame_fns
    ]
    print(f"{len(unannotated_raw_frame_paths)} un-annotated frames")
    # print the first 10 unannotated raw frame file names
    print_first_n(unannotated_raw_frame_paths, n=5)
    print()

    # first tried yolo26n.pt but it did not consistently
    # recognize the vase
    # yolo26s.pt is the next bigger model and it consistently
    # labels the vase as both a cup and a vase
    # oh well
    model = YOLO("yolo26s.pt")
    # with ds.dataset(annotations_pq_fp, schema=parquet_schema,) as metadata:

    # operate on batches of unannotated frames
    # my laptop runs out of GPU memory on batches of 300
    newly_annotated_image_count = 0
    for unannotated_raw_frame_path_batch in itertools.batched(
        unannotated_raw_frame_paths, n=250
    ):
        batch_of_predictions = model.predict(
            unannotated_raw_frame_path_batch,
            project=working_dir,
            stream=True,
            verbose=False,
        )

        batch_of_rows = []

        for p, r in zip(batch_of_predictions, unannotated_raw_frame_path_batch):
            p = p.numpy()

            annotated_frame_path = annotated_frames_dir / r.name

            if len(p.names) == 0:
                batch_of_rows.append(
                    {
                        "raw_image_path": str(r),
                        "annotated_image_path": "",
                        "cropped_image_path": "",
                        "label": "",
                        "confidence": 0,
                        "box": np.asarray([0.0, 0.0, 0.0, 0.0], dtype=np.float32),
                    }
                )
            else:
                label_counter = {label: 0 for label in p.names.values()}
                for b in p.boxes:
                    label = p.names[int(b.cls[0])]
                    cropped_image_path = cropped_image_dir / label / r.name
                    # have we seen this label more than once for this raw image?
                    # if so the cropped file name will be the raw file name
                    # with "-{n}" appended
                    # where n is the current count of this label
                    label_counter[label] += 1
                    label_n = label_counter[label]
                    if label_n > 1:
                        cropped_image_path = cropped_image_path.with_stem(
                            cropped_image_path.stem + f"-{label_n}"
                        )

                    batch_of_rows.append(
                        {
                            "raw_image_path": str(r),
                            "annotated_image_path": str(annotated_frame_path),
                            "cropped_image_path": str(cropped_image_path),
                            "label": label,
                            "confidence": b.conf[0],
                            "box": b.xyxy[0],
                        }
                    )

                # p.show()
                p.save(filename=annotated_frame_path)
                p.save_crop(save_dir=cropped_image_dir, file_name=f"{label}-{r.name}")

            # pprint(batch_of_rows)

        # using the dreaded UUID for file names!
        pq.write_table(
            pa.Table.from_pylist(batch_of_rows, schema=parquet_schema),
            metadata_dir / f"cat-cam-metadata-{uuid7()}.pq",
        )
        newly_annotated_image_count += len(unannotated_raw_frame_path_batch)
        print(f"annotated {newly_annotated_image_count} images")

    # print(f'annotated {newly_annotated_image_count} images')


if __name__ == "__main__":
    predict_frames()
    exit(0)
