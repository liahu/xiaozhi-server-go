import websocket
import ssl
import struct
import gzip
import json
import uuid
import os
import time

# ======================== 仅改这3行配置 ========================
APP_KEY = ""          # 你的appid
ACCESS_KEY = ""  # 你的access token
PCM_FILE = "test.pcm"           # 同目录下的16k/16位/单声道PCM文件
URL = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel_nostream"
# ==============================================================


# ======================== 仅改这3行配置 ========================
# APP_KEY = "4761794013"          # 你的appid
# ACCESS_KEY = "xV0RGkBvVwy5ZS4yPTpNn_EZs4_Zc3f7"  # 你的access token
# PCM_FILE = "test.pcm"           # 同目录下的16k/16位/单声道PCM文件
# URL = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel"
# ==============================================================
class AsrResponse:
    def __init__(self):
        self.code = 0
        self.event = 0
        self.is_last_package = False
        self.payload_sequence = 0
        self.payload_size = 0
        self.payload_msg = None

    def to_dict(self):
        return {
            "code": self.code,
            "event": self.event,
            "is_last_package": self.is_last_package,
            "payload_sequence": self.payload_sequence,
            "payload_size": self.payload_size,
            "payload_msg": self.payload_msg
        }


class ProtocolVersion:
    V1 = 0b0001

class MessageType:
    CLIENT_FULL_REQUEST = 0b0001
    CLIENT_AUDIO_ONLY_REQUEST = 0b0010
    SERVER_FULL_RESPONSE = 0b1001
    SERVER_ERROR_RESPONSE = 0b1111

class MessageTypeSpecificFlags:
    NO_SEQUENCE = 0b0000
    POS_SEQUENCE = 0b0001
    NEG_SEQUENCE = 0b0010
    NEG_WITH_SEQUENCE = 0b0011

class SerializationType:
    NO_SERIALIZATION = 0b0000
    JSON = 0b0001

class CompressionType:
    GZIP = 0b0001

class ResponseParser:
    @staticmethod
    def parse_response(msg: bytes) -> AsrResponse:
        response = AsrResponse()
        
        header_size = msg[0] & 0x0f
        message_type = msg[1] >> 4
        message_type_specific_flags = msg[1] & 0x0f
        serialization_method = msg[2] >> 4
        message_compression = msg[2] & 0x0f
        
        payload = msg[header_size*4:]
        
        # 解析message_type_specific_flags
        if message_type_specific_flags & 0x01:
            response.payload_sequence = struct.unpack('>i', payload[:4])[0]
            payload = payload[4:]
        if message_type_specific_flags & 0x02:
            response.is_last_package = True
        if message_type_specific_flags & 0x04:
            response.event = struct.unpack('>i', payload[:4])[0]
            payload = payload[4:]
            
        # 解析message_type
        if message_type == MessageType.SERVER_FULL_RESPONSE:
            response.payload_size = struct.unpack('>I', payload[:4])[0]
            payload = payload[4:]
        elif message_type == MessageType.SERVER_ERROR_RESPONSE:
            response.code = struct.unpack('>i', payload[:4])[0]
            response.payload_size = struct.unpack('>I', payload[4:8])[0]
            payload = payload[8:]
            
        if not payload:
            return response
            
        # 解压缩
        # if message_compression == CompressionType.GZIP:
        #     try:
        #         payload = CommonUtils.gzip_decompress(payload)
        #     except Exception as e:
        #         logger.error(f"Failed to decompress payload: {e}")
        #         return response
                
        # 解析payload
        try:
            if serialization_method == SerializationType.JSON:
                response.payload_msg = json.loads(payload.decode('utf-8'))
        except Exception as e:
            print(f"Failed to parse payload: {e}")
            
        return response


# 1. 读取PCM文件（分块：3200字节=100ms/块）
def read_pcm_file():
    if not os.path.exists(PCM_FILE):
        print(f"❌ 错误：找不到PCM文件 {PCM_FILE}")
        return []
    chunks = []
    with open(PCM_FILE, "rb") as f:
        while True:
            chunk = f.read(3200)
            if not chunk:
                break
            chunks.append(chunk)
    return chunks

# 2. 组装火山引擎要求的二进制包（官方协议）
def build_packet(seq, is_config, audio_data=None, is_last=False):
    # 固定4字节Header（火山引擎强制格式）
    header = bytearray([
        0x11,  # 版本V1 + Header长度1
        0x11 if is_config else (0x23 if is_last else 0x21),  # 消息类型+标记
        0x11,  # JSON序列化 + Gzip压缩
        0x00   # 保留位
    ])
    
    # 消息体
    body = bytearray()
    if is_config:
        # 配置包内容（流式ASR固定参数）
        config = {
            "audio": {"format": "pcm", "rate": 16000, "bits": 16, "channel": 1},
            "request": {"model_name": "bigmodel", "enable_nonstream": False}
        }
        config_bytes = gzip.compress(json.dumps(config).encode("utf-8"))
        body.extend(struct.pack('>i', seq))               # 序列号（大端）
        body.extend(struct.pack('>I', len(config_bytes))) # 数据长度
        body.extend(config_bytes)
    else:
        # 音频包内容
        audio_bytes = gzip.compress(audio_data)
        body.extend(struct.pack('>i', -seq if is_last else seq))  # 最后一包seq为负
        body.extend(struct.pack('>I', len(audio_bytes)))          # 音频长度
        body.extend(audio_bytes)
    
        print(len(audio_bytes))
    return bytes(header) + body

# 3. 主逻辑（修复所有错误）
def main():
    # 读取PCM文件
    pcm_chunks = read_pcm_file()
    if not pcm_chunks:
        return

    # ========== 修复400错误：补充所有强制请求头 ==========
    headers = {
        "X-Api-App-Key": APP_KEY,
        "X-Api-Access-Key": ACCESS_KEY,
        "X-Api-Request-Id": str(uuid.uuid4()),
        "X-Api-Resource-Id": "volc.seedasr.sauc.duration",  # 流式ASR必传
        "X-Api-Sequence": "1"
    }

    # ========== 修复连接关闭：发送逻辑放在on_open里 ==========
    def on_open(ws):
        print("✅ WebSocket连接成功！")
        
        # 第一步：发送配置包（seq=1）
        config_packet = build_packet(1, is_config=True)
        ws.send(config_packet, opcode=websocket.ABNF.OPCODE_BINARY)
        print("📤 配置包发送完成")
        time.sleep(1)  # 等服务端初始化（关键）
        
        # 第二步：分块发送音频
        for idx, chunk in enumerate(pcm_chunks):
            seq = idx + 2
            is_last = (idx == len(pcm_chunks) - 1)
            audio_packet = build_packet(seq, is_config=False, audio_data=chunk, is_last=is_last)
            print(len(audio_packet), len(chunk))
            ws.send(audio_packet, opcode=websocket.ABNF.OPCODE_BINARY)
            print(f"📤 发送音频块{seq}（{len(chunk)}字节），最后一块：{is_last}")
            time.sleep(0.01)  # 间隔200ms，避免流控
        
        print("✅ 所有音频包发送完成，等待识别结果...")

    # 接收识别结果
    def on_message(ws, msg):
        try:
            # 解压缩服务端返回数据
            print(type(msg))
            response = ResponseParser.parse_response(msg)
            result = response.payload_msg
            if "result" in result:
                print(f"\n🎙️ 实时识别结果：{result['result'].get('text', '')}")
            if result.get("is_last", False):
                print(f"\n🏁 最终识别结果：{result['result'].get('final_text', '')}")
                ws.close()
        except Exception as e:
            print(f"\n📥 原始返回数据：{msg[:200]} | 解析错误：{e}")

    # 错误处理
    def on_error(ws, error):
        print(f"\n❌ 错误：{error}")
        if "401" in str(error):
            print("→ 原因：APP_KEY/ACCESS_KEY无效或过期")
        elif "403" in str(error):
            print("→ 原因：并发超限或权限不足")
        ws.close()

    def on_close(ws, close_status_code, close_msg):
        print(f"\n🔒 连接关闭，状态码：{close_status_code }, 消息：{close_msg}")

    # 创建WebSocket连接
    ws = websocket.WebSocketApp(
        url=URL,
        header=headers,
        on_open=on_open,
        on_message=on_message,
        on_error=on_error,
        on_close=on_close
    )

    # 启动连接（SSL忽略+心跳保活）
    ws.run_forever(
        sslopt={"cert_reqs": ssl.CERT_NONE, "check_hostname": False},
        ping_interval=10,  # 10秒心跳保活
        ping_timeout=5
    )

if __name__ == "__main__":
    main()