import time
import struct
import minimalmodbus
import serial
import datetime
from datetime import date
import os

def unpack_meter_data(x,y):
    a = struct.pack('HH', x, y)
    b = struct.unpack('f', a)[0]
    return b

# Meter slave IDs
meters = [1]

# Custom meter file names
meter_files = {
    1: "abgf.csv",
 
}

instrument=[]

# -------- Initialize meters --------
for x in range(len(meters)):
    inst = minimalmodbus.Instrument('/dev/ttyUSB0', meters[x])
    inst.serial.baudrate = 9600
    inst.serial.bytesize = 8
    inst.serial.parity = serial.PARITY_EVEN
    inst.serial.stopbits = 1
    inst.serial.timeout = 1
    inst.mode = minimalmodbus.MODE_RTU
    instrument.append(inst)

# -------- CSV Header --------
header = ("Timestamp,MeterID,P_total,P_r,P_y,P_b,Pf_avg,Pf_r,Pf_y,Pf_b,"
          "S_t,S_r,S_y,S_b,Vl_avg,V_ry,V_yb,V_br,Vln_avg,V_r,V_y,V_b,"
          "I_t,I_r,I_y,I_b,Freq,Energy,Vah\n")

# Create files with header if not exist
for m in meters:
    if not os.path.exists(meter_files[m]):
        with open(meter_files[m], 'w') as f:
            f.write(header)

# -------- Continuous Logging --------
while True:

    try:

        for x in range(len(meters)):

            time_now = datetime.datetime.now()

            test_reg = instrument[x].read_registers(100,118,3)

            P_total = round(unpack_meter_data(test_reg[0],test_reg[1])/1000,3)
            P_r = round(unpack_meter_data(test_reg[2],test_reg[3])/1000,3)
            P_y = round(unpack_meter_data(test_reg[4],test_reg[5])/1000,3)
            P_b = round(unpack_meter_data(test_reg[6],test_reg[7])/1000,3)

            Pf_avg = round(unpack_meter_data(test_reg[16],test_reg[17]),3)
            Pf_r = round(unpack_meter_data(test_reg[18],test_reg[19]),3)
            Pf_y = round(unpack_meter_data(test_reg[20],test_reg[21]),3)
            Pf_b = round(unpack_meter_data(test_reg[22],test_reg[23]),3)

            S_t = round(unpack_meter_data(test_reg[24],test_reg[25])/1000,3)
            S_r = round(unpack_meter_data(test_reg[26],test_reg[27])/1000,3)
            S_y = round(unpack_meter_data(test_reg[28],test_reg[29])/1000,3)
            S_b = round(unpack_meter_data(test_reg[30],test_reg[31])/1000,3)

            Vl_avg = round(unpack_meter_data(test_reg[32],test_reg[33]),2)
            V_ry = round(unpack_meter_data(test_reg[34],test_reg[35]),2)
            V_yb = round(unpack_meter_data(test_reg[36],test_reg[37]),2)
            V_br = round(unpack_meter_data(test_reg[38],test_reg[39]),2)

            Vln_avg = round(unpack_meter_data(test_reg[40],test_reg[41]),2)
            V_r = round(unpack_meter_data(test_reg[42],test_reg[43]),2)
            V_y = round(unpack_meter_data(test_reg[44],test_reg[45]),2)
            V_b = round(unpack_meter_data(test_reg[46],test_reg[47]),2)

            I_t = round(unpack_meter_data(test_reg[48],test_reg[49]),2)
            I_r = round(unpack_meter_data(test_reg[50],test_reg[51]),2)
            I_y = round(unpack_meter_data(test_reg[52],test_reg[53]),2)
            I_b = round(unpack_meter_data(test_reg[54],test_reg[55]),2)

            freq = round(unpack_meter_data(test_reg[56],test_reg[57]),2)
            Energy = round(unpack_meter_data(test_reg[58],test_reg[59])/1000,3)
            Vah = round(unpack_meter_data(test_reg[60],test_reg[61])/1000,3)

            data = f"{time_now},{meters[x]},{P_total},{P_r},{P_y},{P_b},{Pf_avg},{Pf_r},{Pf_y},{Pf_b}," \
                   f"{S_t},{S_r},{S_y},{S_b},{Vl_avg},{V_ry},{V_yb},{V_br},{Vln_avg}," \
                   f"{V_r},{V_y},{V_b},{I_t},{I_r},{I_y},{I_b},{freq},{Energy},{Vah}\n"

            print(data)

            with open(meter_files[meters[x]], 'a') as f:
                f.write(data)

        # ---- Store every 2 seconds ----
        time.sleep(2)

    except Exception as e:
        print("Error:",e)
        time.sleep(2)
