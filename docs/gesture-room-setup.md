# Gesture Room trên laptop

## Màn hình và lịch sử (T10, N06)

Mở PowerShell ở thư mục gốc của repo và chạy:

```powershell
python tools/room_demo.py
```

- **Circle** đảo trạng thái đèn. **Flick** đổi số quạt theo vòng 0 → 1 → 2 → 3 → 0.
- Bấm **26 °C** rồi **32 °C** để mô phỏng vượt ngưỡng 30 °C. Quạt đang tắt sẽ lên số 1. Bấm **26 °C** để xóa cảnh báo. Quạt giữ số đã chọn.
- Lịch sử hiển thị 30 sự kiện gần nhất từ laptop, MQTT và CoreIOT. Trạng thái và lịch sử nằm trong `data/room_demo.sqlite3`. Có thể dùng `--db data/other.sqlite3` để thử một phiên riêng.

## Gateway MQTT cục bộ và Tasmota (T08, T01)

Môi trường Python riêng trên Windows đã được cài ở `%LOCALAPPDATA%\GestureRoom\venv`. Trên máy mới, tạo môi trường và cài gói bằng:

```powershell
python -m venv "$env:LOCALAPPDATA\GestureRoom\venv"
$gesturePython = Join-Path $env:LOCALAPPDATA 'GestureRoom\venv\Scripts\python.exe'
& $gesturePython -m pip install -r tools/requirements.txt
```

Mở hai cửa sổ PowerShell ở thư mục repo. Khai báo biến `$gesturePython` như trên trong mỗi cửa sổ.

```powershell
# Cửa sổ 1
& $gesturePython tools/room_gateway.py --broker
# Cửa sổ 2
& $gesturePython tools/room_gateway.py --local-host 127.0.0.1 --auto-fan
```

Khi gateway in `Local: MQTT connected`, từ cửa sổ thứ ba có thể gửi:

```powershell
$gesturePython = Join-Path $env:LOCALAPPDATA 'GestureRoom\venv\Scripts\python.exe'
& $gesturePython tools/room_gateway.py --inject circle
& $gesturePython tools/room_gateway.py --inject flick
& $gesturePython tools/room_gateway.py --inject cool
& $gesturePython tools/room_gateway.py --inject tasmota
```

Broker thử chỉ lắng nghe trên `127.0.0.1:1884`. Gateway nhận `gesture-room/sim/event` (mỗi cử chỉ có `id`), nhận JSON định dạng Tasmota từ `gesture-room/sim/tasmota/SENSOR`, công bố trạng thái ở `gesture-room/sim/state` và lệnh ra mô phỏng ở `gesture-room/sim/command`. Với ESP32-C3 relay thật, còn cần kiểm tra Tasmota, mẫu JSON DHT20 thực tế, broker trong mạng lab và cách mạch nhận lệnh. [Tài liệu tích hợp Tasmota](https://coreiot.io/docs/) · [Tài liệu cảm biến AHT2x](https://tasmota.github.io/docs/AHT2x/)

### Chạy với hub và relay thật

Laptop phát hotspot Windows (địa chỉ mặc định của laptop trên hotspot là `192.168.137.1`). Hub YoloUNO vào hotspot này, nên hub coi địa chỉ gateway Wi-Fi của nó là broker và gửi cử chỉ tới cổng 1884. Broker phải nghe trên địa chỉ hotspot, không chỉ `127.0.0.1`.

Mở cổng 1884 một lần, trong PowerShell chạy bằng quyền Administrator:

```powershell
New-NetFirewallRule -DisplayName "Gesture Room MQTT" -Direction Inbound -Protocol TCP -LocalPort 1884 -Action Allow
```

Trên mạch relay Tasmota (ESP32-C3), vào Configuration → MQTT: Host `192.168.137.1`, Port `1884`, Topic `relay4`. Trong Console gõ `TelePeriod 10` để mạch gửi nhiệt độ mỗi 10 giây.

```powershell
# Cửa sổ 1
& $gesturePython tools/room_gateway.py --broker --bind 192.168.137.1
# Cửa sổ 2
& $gesturePython tools/room_gateway.py --local-host 192.168.137.1 --tasmota-topic relay4 --auto-fan
```

Hub in `# mqtt connected to <địa chỉ>:1884` khi đã nối được.

Nếu hub và laptop cùng vào hotspot điện thoại, gateway Wi-Fi của hub là điện thoại chứ không phải laptop. Khi đó mở cổng serial của hub (115200) và gõ `b <IP của laptop>`, ví dụ `b 10.211.91.202`. Hub lưu địa chỉ này trong bộ nhớ và dùng lại sau khi khởi động lại; gõ `b` trống để quay về gateway Wi-Fi. Windows phải xếp mạng đó là **Private**: ở hồ sơ Public, máy này bỏ qua mọi luật cho phép kết nối vào, nên mở cổng 1884 cũng không có tác dụng. Lưu ý `192.168.137.1` có thể đã bị card ảo VMware chiếm. Mỗi cử chỉ hub gửi `{"action": "circle" | "flick", "id": "gesture-hub-<mac>-<số khởi động>-<thứ tự>"}` lên `gesture-room/sim/event`, rồi theo dõi `gesture-room/sim/state` để đèn LED trên hub (GPIO48) bật tắt theo trạng thái đèn của phòng.

Gateway điều khiển relay theo trạng thái phòng: relay 1 là đèn, relay 2, 3, 4 là quạt mức 1, 2, 3 (mỗi lúc chỉ một relay quạt bật, relay cũ tắt trước). Gateway đọc nhiệt độ từ `tele/relay4/SENSOR`.

## CoreIOT (T15, T11, T12, T13)

Gateway tên **Gesture Room Laptop Gateway** bật tùy chọn **Is gateway**. Thiết bị con tên **Gesture Room Simulator**, dùng hồ sơ **Gesture Room Simulation**. Dashboard **Gesture Room · Mô phỏng** đọc `temperature`, `humidity`, `lightOn`, `fanLevel`, `highTemperature`.

Khi máy truy cập được MQTT có mã hóa ở `app.coreiot.io:8883`, chạy hai lệnh sau trong hai cửa sổ ở thư mục repo:

```powershell
$gesturePython = Join-Path $env:LOCALAPPDATA 'GestureRoom\venv\Scripts\python.exe'
& $gesturePython tools/room_gateway.py --core-host app.coreiot.io
python tools/room_demo.py --cloud-rules
```

Nhập **Access Token của Gesture Room Laptop Gateway** tại lời nhắc trong terminal. Gateway dùng `v1/gateway/connect`, `v1/gateway/telemetry` và `v1/gateway/rpc`. Widget đèn gọi `getState` và `setState`; điều khiển quạt gọi `getFanLevel` và `setFanLevel`.

Tệp `gesture-room-rule-chain.json` có thể import vào CoreIOT và gán làm **Default rule chain** của hồ sơ **Gesture Room Simulation**. Rule Chain xử lý cảnh báo theo hồ sơ, lưu telemetry, chuyển RPC của widget và gọi `ensureFanOn` khi số đo mô phỏng ≥ 30 °C và quạt đang tắt. Cảnh báo mức Warning tạo từ 30 °C, tự xóa dưới 30 °C. Dùng mục **Alarms** để xem trạng thái.

Khi gateway báo `CoreIOT: MQTT connected`, kiểm tra thiết bị có telemetry, bấm điều khiển đèn/quạt từ dashboard và xem lịch sử trên laptop. Để kiểm tra Rule Chain, đặt quạt về 0, bấm **26 °C → 32 °C** trên laptop. Quạt cần lên số 1 do RPC từ CoreIOT. Bấm **26 °C** để kiểm tra xóa cảnh báo. [Gateway MQTT API](https://thingsboard.io/docs/reference/gateway-api/overview/) · [CoreIOT Rule Engine](https://coreiot.io/docs/gioi-thieu-rule-engine-2/)

## Thu mẫu và nhận dạng bằng CSV (T05, phần chung)

Mỗi CSV là một lần làm cử chỉ và dùng tiêu đề của firmware. Đặt bản ghi thật vào `data/train` và `data/eval`; tên bắt đầu bằng `idle_`, `circle_` hoặc `flick_`. Tách lượt thu và người thu giữa hai tập nếu cần đo kết quả với người chưa từng dạy. Mỗi lớp cần ít nhất hai bản ghi để chạy lệnh train. Dùng nhiều lượt thực tế cho đánh giá.

```powershell
python tools/gesture_model.py train data/train data/gesture_model.json
python tools/gesture_model.py evaluate data/gesture_model.json data/eval
python tools/gesture_model.py predict data/gesture_model.json data/eval/flick_person2_001.csv
```

Mô hình thử dùng trung bình, độ lệch chuẩn và khoảng biến thiên của sáu trục để so sánh với tâm từng lớp. Kết quả đánh giá là ma trận nhầm lẫn trên các tệp kiểm tra; công cụ từ chối đánh giá lại các tệp đã đưa vào huấn luyện. Mô hình JSON hiện chạy trên laptop. Tích hợp nhận dạng trực tiếp trên wand và đo độ trễ toàn hệ thống cần phần thiết bị. Dữ liệu `--demo` dùng để kiểm tra công cụ.
## Demo CoreIOT qua HTTPS, không cần cắm mạch

Dashboard **Gesture Room · Mô phỏng** đã có thẻ nhiệt độ, độ ẩm, biểu đồ 1 giờ, bảng cảnh báo, nút đèn, nút quạt 0–3 và bảng dữ liệu. Khi chưa có dữ liệu, các thẻ hiển thị `N/A`; đó là trạng thái chưa kết nối, không phải số đo 0.

Nếu MQTT/TLS `app.coreiot.io:8883` không truy cập được, có thể dùng HTTPS để chạy **thiết bị mô phỏng trực tiếp**. Cách này dùng **Access Token của Gesture Room Simulator**, không dùng token của **Gesture Room Laptop Gateway**. Token chỉ được nhập tại lời nhắc ẩn trong PowerShell, không ghi vào lệnh, tệp hay Git.

Mở hai cửa sổ PowerShell ở thư mục gốc của repo:

```powershell
# Cửa sổ 1: giao diện mô phỏng trên laptop
python tools/room_demo.py --cloud-rules

# Cửa sổ 2: kết nối thiết bị mô phỏng với CoreIOT qua HTTPS
python tools/coreiot_http_demo.py
```

Trong CoreIOT, vào **Devices → Gesture Room Simulator → Copy access token**. Dán token vào cửa sổ 2 khi dòng `Gesture Room Simulator access token:` xuất hiện; PowerShell sẽ không hiện ký tự đã nhập. Giữ cửa sổ 2 mở để nhận điều khiển từ xa. Không gửi token vào chat hay chụp màn hình có token.

Trên giao diện laptop, bấm **26 °C**, rồi **Đặt lại đèn và quạt** để quạt ở mức 0. Bấm **32 °C**. Khi Rule Chain chạy, lịch sử phải có dòng `Laptop / Cập nhật môi trường` ở 32 °C, quạt 0, tiếp theo là `CoreIOT / Bật quạt tự động`, quạt số 1. Dashboard sẽ cập nhật `fanLevel = 1`. Bấm **26 °C** để kiểm tra cảnh báo tự xóa. Bạn cũng có thể bấm điều khiển đèn và quạt trên dashboard khi cửa sổ 2 còn chạy, rồi xem lịch sử ở laptop. Cửa sổ 2 in thông báo nhận RPC và các sự kiện đã gửi, không in token. Có thể gửi một trạng thái rồi thoát bằng `python tools/coreiot_http_demo.py --once`, nhưng chế độ này không nhận điều khiển từ xa.

Chế độ HTTPS này là **demo thiết bị mô phỏng trực tiếp** cho dashboard và RPC. Rule Chain **Gesture Room - Tự động bật quạt** đã được nhập và gán làm Default rule chain của hồ sơ **Gesture Room Simulation**. Chế độ `--cloud-rules` tắt việc tự bật quạt trong ứng dụng laptop, nên dòng `CoreIOT / Bật quạt tự động` chứng minh lệnh từ CoreIOT. Đã thử thành công với HTTPS ngày 26/11/2026. Phần **MQTT Gateway API T15** và relay thật vẫn cần thử riêng khi có phần cứng.

[CoreIOT kết nối và gửi dữ liệu](https://coreiot.io/docs/ket-noi-va-gui-du-lieu/) · [ThingsBoard HTTP telemetry](https://thingsboard.io/docs/reference/http-api/telemetry/) · [ThingsBoard HTTP RPC](https://thingsboard.io/docs/reference/http-api/rpc/)
