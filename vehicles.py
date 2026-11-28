import logging

import streamlit as st
import pandas as pd

from FastALPR import PlateRecognitionProcessor, get_alpr
from backend.database import DatabaseManager
from backend.parking_service import ParkingService
from streamlit_webrtc import WebRtcMode, webrtc_streamer


class _ExpectedIceCompletionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not (
            record.name == "streamlit_webrtc.webrtc"
            and record.getMessage()
            == "Error occurred while parsing candidate : Invalid candidate attribute: "
        )


logging.getLogger("streamlit_webrtc.webrtc").addFilter(
    _ExpectedIceCompletionFilter()
)


def _register_vehicle(parking_service, db, license_plate, vehicle_name):
    license_plate = license_plate.strip().upper()
    vehicle_name = vehicle_name.strip()

    if not license_plate:
        raise ValueError("Please enter a license plate number.")

    if not vehicle_name:
        raise ValueError("Please enter the vehicle make or model.")

    result = parking_service.register_vehicle(license_plate)

    with db.connect() as conn:
        conn.execute(
            """
            UPDATE vehicles
            SET vehicle_name = ?
            WHERE license_plate = ?
            """,
            (vehicle_name, license_plate)
        )
        conn.commit()

    return result


@st.fragment(run_every=1)
def _show_camera_registration(parking_service, db):
    alpr = get_alpr()
    webrtc_ctx = webrtc_streamer(
        key="vehicle-license-plate-camera",
        mode=WebRtcMode.SENDRECV,
        video_processor_factory=lambda: PlateRecognitionProcessor(alpr),
        media_stream_constraints={"video": True, "audio": False},
        async_processing=True,
    )

    processor = webrtc_ctx.video_processor
    prediction = processor.latest_prediction if processor else None

    if prediction:
        st.metric("Live License Plate Prediction", prediction)
    else:
        st.info("Point the camera at a license plate to get a prediction.")

    if st.button(
        "Accept prediction and register",
        disabled=not prediction,
        width="stretch",
        key="accept_camera_plate",
    ):
        vehicle_name = st.session_state.get("vehicle_name_input", "")

        try:
            result = _register_vehicle(
                parking_service,
                db,
                prediction,
                vehicle_name,
            )
        except ValueError as error:
            st.error(str(error))
        else:
            st.session_state["vehicle_camera_active"] = False
            st.session_state["vehicle_camera_success"] = (
                f"Vehicle {result['license_plate']} registered successfully! "
                f"Assigned space: {result['space_number']}"
            )
            st.rerun(scope="app")


def show_vehicles():

    # Page heading
    st.title("Vehicle Management")
    st.write("Register vehicles and manage vehicle information.")
    st.divider()

    # Connect to database
    db = DatabaseManager()
    db.initialize_database()

    parking_service = ParkingService(db)

    # Add vehicle_name column if it does not already exist
    with db.connect() as conn:

        columns = [
            column["name"]
            for column in conn.execute(
                "PRAGMA table_info(vehicles)"
            ).fetchall()
        ]

        if "vehicle_name" not in columns:
            conn.execute(
                "ALTER TABLE vehicles ADD COLUMN vehicle_name TEXT"
            )

    # Make sure all 100 parking spaces exist
    existing_spaces = parking_service.get_all_spaces()

    existing_space_numbers = {
        space["space_number"] for space in existing_spaces
    }

    letters = "ABCDEFGHIJ"

    for letter in letters:
        for number in range(1, 11):

            space_number = f"{letter}{number}"

            if space_number not in existing_space_numbers:
                db.add_parking_space(space_number)

    # Vehicle registration section
    st.subheader("Register a Vehicle")

    with st.container(border=True):
        vehicle_name = st.text_input(
            "Vehicle Make or Model",
            placeholder="Example: Toyota Camry",
            key="vehicle_name_input",
        )

        with st.form("vehicle_form"):
            license_plate = st.text_input(
                "License Plate Number",
                placeholder="Example: ABC123",
            )

            submitted = st.form_submit_button(
                "Register Vehicle",
                width="stretch",
            )

            if submitted:
                try:
                    result = _register_vehicle(
                        parking_service,
                        db,
                        license_plate,
                        vehicle_name,
                    )
                except ValueError as error:
                    st.error(str(error))
                else:
                    st.success(
                        f"Vehicle registered successfully! "
                        f"Assigned space: {result['space_number']}"
                    )

        camera_success = st.session_state.pop("vehicle_camera_success", None)
        if camera_success:
            st.success(camera_success)

        if st.session_state.get("vehicle_camera_active", False):
            if st.button("Stop camera", key="stop_vehicle_camera"):
                st.session_state["vehicle_camera_active"] = False
                st.rerun()

            _show_camera_registration(parking_service, db)
        elif st.button(
            "Register using camera",
            width="stretch",
            key="start_vehicle_camera",
        ):
            st.session_state["vehicle_camera_active"] = True
            st.rerun()

    st.write("")
    st.divider()

    # Registered vehicles section
    st.subheader("Registered Vehicles")

    # Retrieve vehicle information from SQLite
    with db.connect() as conn:

        vehicle_data = pd.read_sql_query(
            """
            SELECT
                v.license_plate AS 'License Plate',
                COALESCE(v.vehicle_name, '') AS 'Vehicle',
                CASE
                    WHEN p.status = 'ASSIGNED' THEN 'Assigned'
                    WHEN p.status = 'OCCUPIED' THEN 'Occupied'
                    ELSE 'Registered'
                END AS 'Status'
            FROM vehicles v
            LEFT JOIN parking_sessions s
                ON v.vehicle_id = s.vehicle_id
                AND s.status = 'ACTIVE'
            LEFT JOIN parking_spaces p
                ON s.space_id = p.space_id
            ORDER BY v.license_plate
            """,
            conn
        )

    # Display vehicle count
    st.metric(
        "Total Registered Vehicles",
        len(vehicle_data)
    )

    if not vehicle_data.empty:

        st.dataframe(
            vehicle_data,
            width="stretch",
            hide_index=True
        )

    else:

        st.info("No vehicles have been registered yet.")

    st.caption("Smart Park Management System")
