import re


GENERAL = '通用'
INSTRUMENTS = '分析仪器'
ION_CHROMATOGRAPHY = '分析仪器 · 离子色谱'

# Each entry contains an English term, its preferred translation, and recognized variants.
GLOSSARIES = {
    GENERAL: (),
    '软件': (
        ('runtime environment', '运行时环境', ('运行时间环境', '运行环境')),
        ('dependency injection', '依赖注入', ('依赖性注入',)),
        ('exception handling', '异常处理', ('例外处理',)),
        ('user interface', '用户界面', ('用户接口',)),
        ('source code', '源代码', ('来源代码',)),
        ('memory leak', '内存泄漏', ('记忆泄漏',)),
        ('backward compatibility', '向后兼容性', ('后向兼容性', '反向兼容性')),
        ('application programming interface', '应用程序编程接口', ('应用程序程序设计界面',)),
    ),
    '硬件': (
        ('motherboard', '主板', ('母板',)),
        ('expansion slot', '扩展插槽', ('扩张槽', '扩充槽')),
        ('heat sink', '散热器', ('热沉', '热汇')),
        ('power supply unit', '电源模块', ('电力供应单元', '供电单元')),
        ('solid-state drive', '固态硬盘', ('固态驱动器',)),
        ('device driver', '设备驱动程序', ('装置驾驶员',)),
        ('boot sequence', '启动顺序', ('引导序列',)),
        ('hardware acceleration', '硬件加速', ()),
    ),
    '机械': (
        ('rolling bearing', '滚动轴承', ('滚动承载',)),
        ('ball screw', '滚珠丝杠', ('球形螺丝', '球螺杆')),
        ('shaft coupling', '联轴器', ('轴耦合器', '轴联接器')),
        ('surface roughness', '表面粗糙度', ('表面粗糙性',)),
        ('tightening torque', '紧固扭矩', ('拧紧转矩', '紧固力矩')),
        ('feed rate', '进给速率', ('进料率', '馈送速率')),
        ('dimensional tolerance', '尺寸公差', ('尺寸容差',)),
        ('gear backlash', '齿侧间隙', ('齿轮反冲', '齿轮背隙')),
    ),
    '电子': (
        ('printed circuit board', '印制电路板', ('印刷线路板', '印刷电路板')),
        ('pull-up resistor', '上拉电阻', ('拉升电阻器', '上提电阻器')),
        ('decoupling capacitor', '去耦电容', ('解耦电容器', '脱耦电容器')),
        ('voltage ripple', '电压纹波', ('电压波纹', '电压涟漪')),
        ('signal integrity', '信号完整性', ('信号完整度',)),
        ('switching frequency', '开关频率', ('切换频率',)),
        ('ground plane', '接地平面', ('地面平面',)),
        ('quiescent current', '静态电流', ('静止电流',)),
    ),
    INSTRUMENTS: (
        ('method detection limit', '方法检出限', ('该方法的检测限', '该方法的检出限', '方法检测极限', '方法检测限', '方法探测限度')),
        ('minimum quantitation limit', '最低定量限', ('最低量子限值', '最小定量限值', '最低定量极限')),
        ('limit of quantitation|limit of quantification|quantitation limit|quantification limit', '定量限',
         ('最低量子限值', '数量限制', '量化限值', '定量极限', '量子限值')),
        ('precision and accuracy', '精密度和准确度', ('精度和精度', '精度与精度', '精确度和准确度', '精度和准确性')),
        ('flow cell', '流通池', ('流动单元格', '流动池', '流动电池')),
        ('calibration curve', '校准曲线', ('标定曲线',)),
        ('relative standard deviation', '相对标准偏差', ('相对标准差',)),
        ('blank sample', '空白样品', ('空白标本',)),
        ('wavelength', '波长', ()),
        ('signal-to-noise ratio', '信噪比', ('信号与噪音比',)),
    ),
    ION_CHROMATOGRAPHY: (
        ('1,5-diphenylcarbazide|diphenylcarbazide', '二苯碳酰二肼',
         ('二苯基碳酸二甲酯', '二苯基卡巴唑', '二苯基咔巴腙', '二苯基卡巴肼', '二苯碳酰二氮')),
        ('ion chromatography', '离子色谱', ('离子层析', '离子色谱学')),
        ('post-column derivatization|post-column derivatisation', '柱后衍生', ('柱后衍生化', '柱后衍生化处理', '后柱衍生化')),
        ('carry-over|carryover', '进样残留', ('结转', '检查是否存在残留', '检测残留', '交叉残留')),
        ('injection volume', '进样体积', ('注入体积', '注射量', '注射体积')),
        ('hexavalent chromium', '六价铬', ()),
        ('guard column', '保护柱', ('保护栏', '警卫栏')),
        ('eluent', '淋洗液', ('洗脱剂', '洗脱液')),
        ('reaction coil', '反应盘管', ('反应线圈',)),
        ('peak area', '峰面积', ('峰区', '峰值区域')),
    ),
}


def terms_for(name):
    terms = GLOSSARIES[name]
    return GLOSSARIES[INSTRUMENTS] + terms if name == ION_CHROMATOGRAPHY else terms


def source_term(value):
    return re.sub(r'[\s\-‐‑–]+', ' ', value.strip().casefold())


def glossary_entries(name, custom=()):
    entries = {}
    for english, preferred, alternatives in terms_for(name):
        for variant in english.split('|'):
            label = '1,5-' + preferred if variant == '1,5-diphenylcarbazide' else preferred
            entries[source_term(variant)] = (variant, label, alternatives)
    for english, preferred in custom:
        key = source_term(english)
        if not key.strip():
            continue
        previous = entries.get(key)
        alternatives = tuple(
            variant for variant in (previous[1], *previous[2]) if variant not in preferred
        ) if previous else ()
        entries[key] = (english, preferred, alternatives)
    return entries


def apply_glossary(translations, name, custom=(), translate_fragments=None, originals=()):
    entries = glossary_entries(name, custom)
    if not entries:
        return translations
    alternatives = [
        r'[\s\-‐‑–]+'.join(map(re.escape, key.split()))
        for key in sorted(entries, key=len, reverse=True)
    ]
    pattern = re.compile(r'(?<!\w)(?:' + '|'.join(alternatives) + r')(?!\w)', re.I)
    for original in originals:
        if source_term(original) in entries:
            translations.setdefault(original, original)

    pending = {}
    fragments = {}
    for original, chinese in translations.items():
        exact = entries.get(source_term(original))
        if exact:
            translations[original] = exact[1]
            continue
        matches = [(match, rule) for match in pattern.finditer(original)
                   if (rule := entries.get(source_term(match[0]))) is not None]
        for _, (_, preferred, variants) in matches:
            # A translated reagent name often already carries its numerical prefix.
            if preferred == '1,5-二苯碳酰二肼':
                preferred = '二苯碳酰二肼'
            for variant in sorted(variants, key=len, reverse=True):
                replacement = preferred
                if variant == '检查是否存在残留':
                    replacement = '检查是否存在' + preferred
                elif variant == '检测残留':
                    replacement = '检测' + preferred
                chinese = chinese.replace(variant, replacement)
        translations[original] = chinese
        if translate_fragments and any(rule[1] not in chinese for _, rule in matches):
            parts = []
            offset = 0
            for match, (_, preferred, _) in matches:
                fragment = original[offset:match.start()].strip()
                parts.extend(((fragment, True), (preferred, False)))
                if fragment:
                    fragments.setdefault(fragment, None)
                offset = match.end()
            fragment = original[offset:].strip()
            parts.append((fragment, True))
            if fragment:
                fragments.setdefault(fragment, None)
            pending[original] = parts
    if pending:
        translated_fragments = translate_fragments(fragments) if fragments else {}
        for original, parts in pending.items():
            translations[original] = ''.join(
                translated_fragments.get(part, part) if is_fragment else part for part, is_fragment in parts
            )
    return translations
