"""Functional categories for browsing, independent of the user's groups."""
import re

# Prefer specific supplier categories to text like "sensor connector" or "low power".
_RULES = (
    ("Connectors", r"connector|receptacle|board.to.board|连接器|排针|排母|接插件"),
    ("Protection", r"\besd\b|\btvs\b|surge protection|resettable fuse|静电|保护二极管|保险丝"),
    ("Memory", r"\b(?:flash|eeprom|sram|dram|nand|fram)\b|存储器"),
    ("MCU", r"microcontrollers?|\bmcu\b|微控制器|单片机"),
    ("Sensors", r"\bsensors?\b|accelerometer|gyroscope|\bimu\b|传感器|陀螺仪"),
    ("Power", r"power management|regulators?|\bldo\b|dc.?dc|battery|charger|buck converter|boost converter|稳压|电池|电源"),
    ("Analog", r"analog front.end|analog switch|multiplexer|amplifier|\b(?:afe|adc|dac)\b|运算放大器|模拟开关"),
    ("Clock", r"crystal|oscillator|晶振|晶体谐振"),
    ("Optoelectronics", r"\bleds?\b|opto(coupler|isolator)|photo(diode|transistor)|发光二极管|光耦"),
    ("Passives", r"resistors?|capacitors?|inductors?|ferrite beads?|电容|电阻|电感|磁珠"),
    ("Discrete", r"mosfet|diodes?|transistors?|\bbjt\b|二极管|三极管|场效应"),
    ("Interface", r"transceiver|interface ic|level shifter|接口芯片"),
    ("RF", r"\brf\b|antenna|bluetooth|射频|天线"),
    ("Logic", r"logic gates?|flip.flop|逻辑门"),
)


def classify(record, catalog: str = "") -> str:
    for text in (catalog, record.description):
        for category, pattern in _RULES:
            if re.search(pattern, text, re.IGNORECASE):
                return category
    for group in record.groups:
        if group in ("MCU", "Power", "RF"):
            return group
        if group in ("Connector", "Sensor", "Passive", "Crystal"):
            return "Clock" if group == "Crystal" else group + "s"
    if record.mpn.upper().startswith(("LED_", "LED-")):
        return "Optoelectronics"
    references = {
        "J": "Connectors", "CN": "Connectors", "CON": "Connectors",
        "C": "Passives", "R": "Passives", "L": "Passives",
        "Q": "Discrete", "D": "Discrete", "Y": "Clock", "LED": "Optoelectronics",
    }
    return references.get(record.reference.upper().rstrip("?"), "Unclassified")
