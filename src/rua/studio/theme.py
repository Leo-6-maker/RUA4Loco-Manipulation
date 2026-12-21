"""Desktop appearance and labels."""

STYLE = """
QWidget {font-family:'Microsoft YaHei UI'; font-size:10pt; color:#203848;}
QWidget#window,QScrollArea,QWidget#scroll {background:#ebf0f4;border:0;}
QFrame#card {background:white; border:1px solid #dce4ea; border-radius:10px;}
QLabel {background:transparent;}
QLabel#title {font: bold 13pt 'Microsoft YaHei UI'; color:#122f42;}
QLabel#brand {font:bold 16pt 'Segoe UI';color:#0a3445;}
QLabel#muted {color:#607988; font-size:9pt;}
QLabel#teal {color:#00796f; font-weight:bold;}
QLabel#value {font:bold 12pt 'Consolas';color:#0f4854;}
QLabel#code {font:10pt 'Consolas'; color:#294352;}
QPushButton,QComboBox,QDoubleSpinBox,QSpinBox {background:white; padding:5px 9px; border-radius:6px; border:1px solid #cad6df; min-height:21px;}
QPushButton:hover,QComboBox:hover {border:1px solid #078e85; color:#067f79; background:#edfaf9;}
QPushButton:disabled,QComboBox:disabled {color:#9cadb7; background:#eff3f6; border-color:#dfe7ea;}
QPushButton#nav {min-height:29px; padding:5px 16px; background:transparent; font-weight:bold; border:0; color:#537080;}
QPushButton#nav:checked {background:#143a4c;color:white;}
QPushButton#primary:enabled {background:#007e76;border:1px solid #007e76;color:white;font-weight:bold;}
QPushButton#primary:hover:enabled {background:#04655f;}
QPushButton#stop:enabled {color:#ad4637;}
QSlider::groove:horizontal {height:6px;background:#dce6eb; border-radius:3px;}
QSlider::sub-page:horizontal {background:#078e85;border-radius:3px;}
QSlider::handle:horizontal {background:#087a71;width:14px; margin:-5px 0; border-radius:7px;}
QScrollBar:vertical {background:#e7edf1;width:8px;}
QScrollBar::handle:vertical {background:#b5c6d1;min-height:35px;border-radius:4px;}
QCheckBox {spacing:5px;font-size:9pt;}
QToolTip {background:#123546;color:white;padding:4px;}
"""
SKILL_NAMES = {
    "observe": "观测",
    "move_base": "移动底盘",
    "approach_object": "接近目标",
    "reach": "伸手",
    "grasp": "抓取",
    "lift": "抬升",
    "place": "放置",
    "retract": "收臂",
}
TASK_NAMES = {"mobile_reach": "移动触达", "mobile_pick": "移动抓取", "pick_place": "抓取并放置"}
FAULT_NAMES = {
    "none": "无故障",
    "first_grasp_failure": "首次抓空",
    "persistent_grasp_failure": "持续抓空",
    "target_displacement": "目标移位",
    "object_slip": "物体滑落",
}
STATES = {
    "ready": "就绪",
    "running": "运行中",
    "done": "执行完成",
    "failed": "失败",
    "cancelled": "已停止",
    "sample": "离散观测",
}
SWITCHES = {
    "precondition_check": "前置检查",
    "execution_monitor": "执行监测",
    "outcome_verification": "结果验证",
    "local_recovery": "局部恢复",
}
