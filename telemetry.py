import datetime
import json
import logging
import os
import struct
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import minimalmodbus
import serial


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()],
)
log = logging.getLogger(__name__)

# The meter sends samples to the dashboard over HTTPS. The dashboard writes
# them to ClickHouse on Coolify's private network.
INGEST_URL = os.getenv("DASHBOARD_INGEST_URL", "").strip()
INGEST_TOKEN = os.getenv("INGEST_TOKEN", "")
MAX_BUFFER = 500
OFFLINE_LOG_EVERY = 30

pending_samples = []
offline_counter = 0


def unpack_meter_data(x, y):
    """Decode two Modbus registers as a 32-bit float."""
    return struct.unpack("f", struct.pack("HH", x, y))[0]


def try_flush_buffer():
    """POST queued samples to the dashboard; retain them if it is offline."""
    global pending_samples, offline_counter
    if not pending_samples:
        return True

    try:
        if not INGEST_URL:
            raise RuntimeError("Set DASHBOARD_INGEST_URL to the dashboard ingestion URL")
        if not INGEST_TOKEN:
            raise RuntimeError("Set INGEST_TOKEN to the shared ingestion secret")

        payload = json.dumps(pending_samples, separators=(",", ":")).encode("utf-8")
        request = Request(
            INGEST_URL,
            data=payload,
            headers={
                "Authorization": f"Bearer {INGEST_TOKEN}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        with urlopen(request, timeout=10) as response:
            if response.status not in (200, 202):
                raise RuntimeError(f"Dashboard returned HTTP {response.status}")

        uploaded = len(pending_samples)
        pending_samples = []
        offline_counter = 0
        log.info("Uploaded %d sample(s) through the dashboard API.", uploaded)
        return True
    except (HTTPError, URLError, TimeoutError, RuntimeError, OSError) as exc:
        offline_counter += 1
        if offline_counter % OFFLINE_LOG_EVERY == 1:
            log.warning(
                "Dashboard upload failed (attempt %d); %d sample(s) buffered: %s",
                offline_counter,
                len(pending_samples),
                exc,
            )
        return False


def buffer_sample(sample):
    """Keep pending samples bounded while the dashboard is unreachable."""
    if len(pending_samples) >= MAX_BUFFER:
        pending_samples.pop(0)
        log.warning("Buffer full (%d). Oldest sample dropped.", MAX_BUFFER)
    pending_samples.append(sample)


meters = list(range(1, 11))
meter_files = {meter_id: f"tf1ss{meter_id}.csv" for meter_id in meters}
instruments = []

for meter_id in meters:
    instrument = minimalmodbus.Instrument("/dev/ttyUSB0", meter_id)
    instrument.serial.baudrate = 9600
    instrument.serial.bytesize = 8
    instrument.serial.parity = serial.PARITY_EVEN
    instrument.serial.stopbits = 1
    instrument.serial.timeout = 1
    instrument.mode = minimalmodbus.MODE_RTU
    instruments.append(instrument)

HEADER = (
    "Timestamp,MeterID,P_total,P_r,P_y,P_b,Pf_avg,Pf_r,Pf_y,Pf_b,"
    "S_t,S_r,S_y,S_b,Vl_avg,V_ry,V_yb,V_br,Vln_avg,V_r,V_y,V_b,"
    "I_t,I_r,I_y,I_b,Freq,Energy,Vah\n"
)

for meter_id in meters:
    if not os.path.exists(meter_files[meter_id]):
        with open(meter_files[meter_id], "w", encoding="utf-8") as csv_file:
            csv_file.write(HEADER)


while True:
    for idx, meter_id in enumerate(meters):
        try:
            sample_time = datetime.datetime.now().astimezone()
            timestamp_utc = sample_time.astimezone(datetime.timezone.utc)
            regs = instruments[idx].read_registers(100, 118, 3)

            values = {
                "power_total": round(unpack_meter_data(regs[0], regs[1]) / 1000, 3),
                "power_r": round(unpack_meter_data(regs[2], regs[3]) / 1000, 3),
                "power_y": round(unpack_meter_data(regs[4], regs[5]) / 1000, 3),
                "power_b": round(unpack_meter_data(regs[6], regs[7]) / 1000, 3),
                "pf_avg": round(unpack_meter_data(regs[16], regs[17]), 3),
                "pf_r": round(unpack_meter_data(regs[18], regs[19]), 3),
                "pf_y": round(unpack_meter_data(regs[20], regs[21]), 3),
                "pf_b": round(unpack_meter_data(regs[22], regs[23]), 3),
                "s_total": round(unpack_meter_data(regs[24], regs[25]) / 1000, 3),
                "s_r": round(unpack_meter_data(regs[26], regs[27]) / 1000, 3),
                "s_y": round(unpack_meter_data(regs[28], regs[29]) / 1000, 3),
                "s_b": round(unpack_meter_data(regs[30], regs[31]) / 1000, 3),
                "vl_avg": round(unpack_meter_data(regs[32], regs[33]), 2),
                "v_ry": round(unpack_meter_data(regs[34], regs[35]), 2),
                "v_yb": round(unpack_meter_data(regs[36], regs[37]), 2),
                "v_br": round(unpack_meter_data(regs[38], regs[39]), 2),
                "vln_avg": round(unpack_meter_data(regs[40], regs[41]), 2),
                "v_r": round(unpack_meter_data(regs[42], regs[43]), 2),
                "v_y": round(unpack_meter_data(regs[44], regs[45]), 2),
                "v_b": round(unpack_meter_data(regs[46], regs[47]), 2),
                "i_total": round(unpack_meter_data(regs[48], regs[49]), 2),
                "i_r": round(unpack_meter_data(regs[50], regs[51]), 2),
                "i_y": round(unpack_meter_data(regs[52], regs[53]), 2),
                "i_b": round(unpack_meter_data(regs[54], regs[55]), 2),
                "frequency": round(unpack_meter_data(regs[56], regs[57]), 2),
                "energy": round(unpack_meter_data(regs[58], regs[59]) / 1000, 3),
                "vah": round(unpack_meter_data(regs[60], regs[61]) / 1000, 3),
            }

            csv_values = [
                values["power_total"], values["power_r"], values["power_y"], values["power_b"],
                values["pf_avg"], values["pf_r"], values["pf_y"], values["pf_b"],
                values["s_total"], values["s_r"], values["s_y"], values["s_b"],
                values["vl_avg"], values["v_ry"], values["v_yb"], values["v_br"],
                values["vln_avg"], values["v_r"], values["v_y"], values["v_b"],
                values["i_total"], values["i_r"], values["i_y"], values["i_b"],
                values["frequency"], values["energy"], values["vah"],
            ]
            csv_row = ",".join([str(sample_time), str(meter_id)] + [str(v) for v in csv_values]) + "\n"
            with open(meter_files[meter_id], "a", encoding="utf-8") as csv_file:
                csv_file.write(csv_row)
            log.info(csv_row.strip())

            buffer_sample({
                "timestamp": timestamp_utc.isoformat(),
                "meter_id": meter_id,
                **values,
            })
        except Exception as exc:
            log.error("Meter %s read error: %s", meter_id, exc)

    try_flush_buffer()
    time.sleep(2)
