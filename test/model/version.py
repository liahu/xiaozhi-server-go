# coding:utf-8
from __future__ import print_function
import base64

from volcengine import visual
from volcengine.visual.VisualService import VisualService

if __name__ == '__main__':
    # 初始化视觉服务
    visual_service = VisualService()

    # 设置AK和SK（替换成你自己的）
    visual_service.set_ak('t')
    visual_service.set_sk('tßß==')

    # 1. 读取本地图片并转base64编码（必须步骤）
    image_path = "./1.jpeg"
    try:
        with open(image_path, 'rb') as f:
            image_data = f.read()
            image_base64 = base64.b64encode(image_data).decode('utf-8')
    except FileNotFoundError:
        print(f"错误：找不到图片文件 {image_path}，请检查路径是否正确")
        exit(1)

    # 2. 配置人脸识别请求参数（以人脸检测为例）
    form = {
        "req_key": "face_detect",  # 人脸识别接口标识（人脸检测）
        "image_base64": image_base64,  # 图片base64编码
        "image_url": "",  # 二选一：image_base64 或 image_url，这里用base64所以留空
        "need_face_attributes": 1,  # 是否返回人脸属性（1=返回，0=不返回）
        "need_quality": 1  # 是否返回人脸质量评分（1=返回，0=不返回）
    }

    # 3. 调用接口并处理响应
    try:
        resp = visual_service.cv_process(form)
        print("接口返回结果：")
        print(resp)  # 打印完整响应
        # 解析关键结果（示例）
        if resp.get("code") == 10000:
            face_info = resp.get("data", {}).get("face_info", [])
            print(f"\n检测到人脸数量：{len(face_info)}")
            for idx, face in enumerate(face_info):
                print(f"第{idx+1}个人脸：")
                print(f"  人脸坐标：{face.get('face_rect')}")
                print(f"  性别：{face.get('gender')}")
                print(f"  年龄：{face.get('age')}")
        else:
            print(f"接口调用失败：{resp.get('code')} - {resp.get('message')}")
    except Exception as e:
        print(f"调用接口时发生异常：{str(e)}")