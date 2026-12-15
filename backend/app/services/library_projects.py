"""Catalogue-only defaults for the six-city research collection."""
import re

# Match inside the source city only. Generic municipal reports stay together.
CASES = {
    '臺北市': [
        ('1999 市民熱線', '1999|話務組|研考會蔡組長'),
        ('人事數位助理', '人事處'),
    ],
    '新北市': [
        ('資安實驗室', '資安實驗室'),
        ('1999 人機協作', '1999|0824_新北'),
        ('AI 內控與風險分級', 'AI指引|0914_新北'),
    ],
    '桃園市': [
        ('科技執法與檢舉判讀', '科技執法|交通大隊執法組'),
        ('AI 交通號誌', 'AI號誌|AI交通號誌|交控中心'),
        ('靜桃計畫', '靜桃|噪音控制'),
    ],
    '臺中市': [
        ('陳情整合平台與 1999', '陳情整合平[台臺]|1999'),
        ('智慧雲端辨識系統', '智慧雲端辨識系統|警政治理|打造智慧安全城市'),
        ('地方稅 AI 客服', '地方稅|地稅局|中稅AI|local taxes|稅務機關'),
    ],
    '臺南市': [
        ('AI 登革熱防治', '登革熱|20260820_臺南市政府衛生局'),
        ('文化內容生成平台', '文化影音生成|文化內容生成|文化創生|20260716_臺南市智慧發展中心'),
        ('黃金海岸安全管理', '黃金海岸|20260731_臺南市觀光旅遊局'),
    ],
    '高雄市': [
        ('1999 話務助理', '1999話務'),
        ('一站式 AI 智慧客服', '智慧客服'),
        ('主權 AI 燈塔', '燈塔|主權AI|VLM Benchmark|Linker Vision'),
    ],
}


def project_for(title, metadata):
    if isinstance(metadata.get('project'), str):
        return metadata['project'].strip()
    source = f"{metadata.get('source_path') or ''} {title}".replace('台北','臺北').replace('台中','臺中').replace('台南','臺南')
    city = str(metadata.get('city') or '').replace('台北','臺北').replace('台中','臺中').replace('台南','臺南')
    if city not in CASES:
        cities = [name for name in CASES if name in source or name[:2]+'_' in source]
        if not cities and re.search('北市府|smart[ +]taipei|人事處_116科技計畫', title, re.I):
            cities = ['臺北市']
        if len(cities) != 1:
            return ''
        city = cities[0]
    matches = [name for name, pattern in CASES[city] if re.search(pattern, source, re.I)]
    return city + ' · ' + (matches[0] if len(matches) == 1 else '共用資料')
