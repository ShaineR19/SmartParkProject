from threading import Lock

import av
import streamlit as st
from fast_alpr import ALPR
from streamlit_webrtc import VideoProcessorBase


@st.cache_resource
def get_alpr() -> ALPR:
    return ALPR(
        detector_model="yolo-v9-t-384-license-plate-end2end",
        ocr_model="cct-xs-v2-global-model",
    )


class PlateRecognitionProcessor(VideoProcessorBase):
    def __init__(self, alpr: ALPR) -> None:
        self.alpr = alpr
        self._prediction_lock = Lock()
        self._latest_prediction: str | None = None

    @property
    def latest_prediction(self) -> str | None:
        with self._prediction_lock:
            return self._latest_prediction

    def recv(self, frame: av.VideoFrame) -> av.VideoFrame:
        image = frame.to_ndarray(format="bgr24")
        drawn = self.alpr.draw_predictions(image)
        prediction = next(
            (
                result.ocr.text.strip().upper()
                for result in drawn.results
                if result.ocr is not None and result.ocr.text.strip()
            ),
            None,
        )

        with self._prediction_lock:
            self._latest_prediction = prediction

        annotated_frame = av.VideoFrame.from_ndarray(
            drawn.image,
            format="bgr24",
        )
        if frame.pts is not None:
            annotated_frame.pts = frame.pts
        if frame.time_base is not None:
            annotated_frame.time_base = frame.time_base
        return annotated_frame
