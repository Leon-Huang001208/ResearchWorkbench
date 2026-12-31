"""Bounded, account-owned stock directory; no legacy database or provider lifecycle."""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import stat
import time
from pathlib import Path
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)
MAX_ITEMS = 20000
MAX_BYTES = 8 * 1024 * 1024
TTL = 24 * 60 * 60
# The existing asset search GB2312 initial ranges, without importing its global
# SQLAlchemy/AKShare lifecycle. Non-GB2312 characters do not invent initials.
INITIALS = (
    (-20319, -20284, "a"),
    (-20283, -19776, "b"),
    (-19775, -19219, "c"),
    (-19218, -18711, "d"),
    (-18710, -18527, "e"),
    (-18526, -18240, "f"),
    (-18239, -17923, "g"),
    (-17922, -17418, "h"),
    (-17417, -16475, "j"),
    (-16474, -16213, "k"),
    (-16212, -15641, "l"),
    (-15640, -15166, "m"),
    (-15165, -14923, "n"),
    (-14922, -14915, "o"),
    (-14914, -14631, "p"),
    (-14630, -14150, "q"),
    (-14149, -14091, "r"),
    (-14090, -13319, "s"),
    (-13318, -12839, "t"),
    (-12838, -12557, "w"),
    (-12556, -11848, "x"),
    (-11847, -11056, "y"),
    (-11055, -10247, "z"),
)
# Pure-stdlib Mandarin Pinyin initials for all 3,008 GB2312 Level-2 characters plus
# GBK/CJK characters appearing in live financial security names (disjoint from GB2312 L1).
_EXTRA_PINYIN_BUCKETS: dict[str, str] = {
    "a": "吖嗌嗳嗷坳埯媪嫒岙庵廒拗捱揞暧桉犴獒瑷砹聱螯谙遨鏊鏖铵锕锿霭骜鳌鹌黯",
    "b": (
        "亳俾傧冫勹匕匾卟吡呗哔啵嘣坂坌妣婊婢嬖孛孢岜庳弁弼忭悖愎捭掰摒擘晡杓槟檗殡汴浜滗濞灞灬煲煸狴玢璧瓿甏畀畚瘢瘭癍砭碚碥礴禀秕窆笾筚箅篦簸粑缏缤膑舨"
        "舭芘苄茇荜荸菝萆葆蒡蓓蕃薜蝙裨裱褊褓褙襞豳贲趵跛跸踣蹩逋邴邶醭鐾钚钣钯钸钹铋锛镔镖镳阪鞴飑飙飚饽骠髀髌髟鬓魃鲅鳊鳔鸨鹁鹎龅"
    ),
    "c": (
        "丞亍伥伧侪俦傺冁刍厝叱呲哧啐啜啻嗔嗤嘈噌嚓坼埕塍墀姹娼婵媸嫦孱宸屮岑嵯巛帱廛彳徂徜忏忖忡怅怆怊怵恻悴惆惝憧憷抻搋撺敕昶晁杈杵枞枨柽棰楮榇榱槌槎樗"
        "檚檫殂毳氅氚汆汊涔淙漕潺澶焯爨猝猹琛琮璀璁璨痤瘛瘥瘳皴眵瞠矬砗碜礤祠禅笞篪粲糍绌羼耖脞腠膪舂舛舡艚艟艹苁苌茈茌茺莼菖萃蒇蔟虿蚩蛏蜍蝽螬螭蟾衩裎褚"
        "褫觇谄谌谶豉踔踟踹蹉蹙蹰蹴躔轈辍辏辶遄酲钏钗铖铳锉锸镡镩镲阊陲雠饬馇骖骢骣鬯魑鲳鸱鹑鹚鹾黜黪龀龊"
    ),
    "d": (
        "仃儋凼刂叨呔咄咚哒哚啖啶喋嗒嗲嘀嘟噔坫坻垌垤埭堞妲娣宕岱岽峒嶝巅忉怛怼憝戥揲柢棣椟椴殚氐氘氡沌沓渎澹炖煅燵牍牒玎玳玷瓞甙疔疸瘅癜癫盹眈睇砀砘砥硐"
        "碇碓碲磴礅窦笃笪箪篼簖簟簦籴纛绐缍羝耋耵耷聃胨胴腚芏荻菪萏蔸蚪蠹裆裰褡觌诋谛谠貂赕趸踮踱蹀迨邸酊钭钿铎铛铞铥铫锝镝镦镫阽靼鞑骀骶髑鲷鲽鸫黛黩"
    ),
    "e": "呃噩垩婀屙愕摁珥腭苊莪萼蒽诶谔轭迩铒锇锷颚鲕鳄鸸鹗",
    "f": (
        "俸偾凫匐匚呋呒唪垡妃孚幞幡怫悱扉拊斐枋桴梵棼榧沣淝滏瀵燔狒畈痱砜砝砩祓稃篚绂绋绯缶罘翡腓舫艴芙芾苻茯莩菔葑蘩蚨蜉蜚蝠蝮赙趺跗蹯邡郛酆钫镄阝霏馥驸"
        "鲂鲋鲱鲼鳆麸黻黼鼢"
    ),
    "g": (
        "丐丨亘仡佝倌刿匦卦呙呱咣哏哽哿嗝嘏圪坩垓埚塥妫媾宄尕尜尬尴岣崞崮帼庋廾彀戆戤掴掼搿擀旮旰晷杲枸栝桄桧梏椁槁槔橄毂汩泔涫淦澉牯牿犷猓珙疳痼皈盥睾瞽"
        "矸硌磙笱筻篝簋绀绠绲缑缟罟罡聒肱胍胱膈臌舸艮苷茛莞菰蓋藁虢虼蚣蛄蜾蝈衮袼觏觚觥诂诖诟诰赅赓轱遘郜酐酤钆钴锆锢镉陔鞲馘骼鬲鲑鲠鲧鲴鳏鳜鸪鸹鹘鹳"
    ),
    "h": (
        "冱劐劾咴哕唿喙嗥嗨嗬嚆嚯囫圜堠壑夥奂寰岵峆彗後徨怙恚惚戽扈撖擐攉斛昊晖晗曷桁桦槲沆泓洄洹浍浒浣湟溷滉滹漶潢濠瀚灏烀焓煳猢獾珩珲琥璜瓠瘊癀皓盍砉祜"
        "笏篁篌糇纥绗缋缳翮耠肓胲茴荟荭菡萑蒿蕙蕻薅薨藿蘅虍虺蚝蚵蚶蟥蟪蠖觳訇讧诃诙诨踝轷逅逭遑邗郇醐醢鈥钬铧铪锪锾镬闳阍阖隍隳顸颃颌颔颢馄骅骺鬟鲎鲩鳇鹄"
        "鹕鹱麾黉鼾"
    ),
    "j": (
        "丌乩亟伽佶佼倢倨偈僦僬僭儆冂刭剞劂卩卺厥叽咭哜唧啾喈嗟噍噘噤囝堇墼妗姣婕婧孑孓屐屦岌岬峤崛嵇嵴廑弪彐徼恝憬戋戛戟戢戬扃拮挢捃掎掬搛敫旌暨枧柩桀桊"
        "桕桷椐楗楫榉榘槿橘橛殛毽泾洎洚浃涓湔湫炅爝牮犄犋犍犟狷獍獗玑珈珏琚瑾璟畿疖痂瘕瘠皎皲睑矍矜矶碣礓稷窭笄笈笕笳糨绛缙缣缰羁羯翦耩肼胛胫腈腱艽芨芰苣"
        "苴茭茳荠荩莒菁菅葭蒹蒺蕨蕺虮蚧蛟蛱蠲衿袈裥裾觊觐觖謇讦讵诘谏谫谲豇赆赍赳趄趼跏跤跻跽踺踽蹇蹶迥迦迳遽郏鄄醮醵钅钜铗锏锔锩镌镓镢阄阱隽雎霁靓鞫鞯颉"
        "飓馑骥骱髻鬏鲒鲚鲛鲣鲫鸠鹣鹪鹫麂麇齑龃"
    ),
    "k": (
        "伉佧侃侉倥刳剀匮叩咔哐哙喟喹喾嗑圹垲堀堃夔夼尻岢崆忾恪恺悃悝愦戡揆暌栲氪溘犒狯珂琨疴眍睽瞌瞰稞窠筘箜篑纩绔缂聩胩脍芤莰蒈蒉蒯蔻蛞蝌蝰裉诓诳贶跬轲"
        "逵邝郐醌钪钶铐铠铿锎锞锟锴闶阃阚颏馗骒骷髁髋髡鲲龛"
    ),
    "l": (
        "仂俚俪倮偻冽剌叻呖呤咧唠唳啉啷喱喽嘞嘹噜囵囹坜垅垆埒塄墚奁娈娌嫘嫠寮尥岚崂崃嵝嶙廪徕愣懔戾捋捩摞撸斓旒旯枥柃栊栌栎栳栾棂椋椤楝榄榈橹檑檩殓氇泐泠"
        "泷泸泺洌浏涞渌溧漉漤漯潋澧濂濑熘猁猡獠珑珞琏璐瓴疠疬痨瘌瘘瘰癃癞睐瞵砬砺砻稂稆笠篥簏籁粝粼绫绺缡缧缭罱罹羸翎耒耢耧聆胧胪脔脶膂膦臁舻苈苓茏荦莅莨"
        "蒌蒗蓠蓼蔹蔺藜蛉蛎蜊蝼螂蠃蠊蠡裢裣褛褴詈诔赉趔跞踉躏躐轳轹辂辘辚逦逯遛遴邋郦酃酹醪醴銮鎏钌铑铹铼锂锊锍锒镂镏镙镥镧闾阆雒雳骊骝髅鬣魉鲈鲡鲢鲮鳓鳢"
        "鸬鸾鹂鹨鹩鹭麟黧"
    ),
    "m": (
        "乜仫侔冖冥劢勐咩咪哞唛喵嘧坶墁嫫嬷宀宓岷峁嵋幔弭愍懋懑懵扪敉旄旻昴暝朦杩杪楣殁毪汨沐沔泖泯浼淼渑湄湎溟漭焖熳牦犸猕猸珉瑁甍瘼眄眇眸瞀瞑瞢硭礞祢秣"
        "篾糸縻缈缗缦缪耄耱脒腼艋艨芈苜苠茆茉茗荬莓蓦蘼虻蛑蜢蝥螨蟆蟊蟒蠓蠛袂袤谟谧貊貘邈邙酩鍪钔钼镅镆镘闵霾鞔颟馍髦魅鳗鳘鹋鹛麋麽黾"
    ),
    "n": (
        "伲佞佴侬傩呶咛哝喃喏嗫嗯囔囡坭垴埝妞嬲孥孬廿弩忸怩恁恧捺搦攮旎昵曩柰楠狃猊猱瑙甯疒睨硇耨聍肭胬脲腩臬艿茑萘蘖蛲蝻衄衲袅讷赧蹑辇钕铌铙锘镎陧颞馕驽"
        "鲇鲵鲶黏鼐"
    ),
    "o": "喔噢怄瓯耦讴",
    "p": (
        "丕丿仳俜俳剽匍匏叵哌嘌嘭噗噼圮埤堋姘娉媲嫔嫖帔庀庖彷怦拚掊擗攴攵旆杷枇枰榀殍氆氕泮淠湓溥滂濮爿牝犏狍珀璞甓疋疱癖皤睥瞟笸筢纰缥罴翩胼脬苤葩蒎蚍蜱"
        "螃螵蟛蟠袢裒襻谝貔蹁蹒蹼辔逄邳郫鄱醅钋钷铍锫镤镨陂陴霈颦骈鲆鼙"
    ),
    "q": (
        "丬亓佥俅俟倩凵劁劬吣嗪嘁噙圊圻妾嫱屺岍岐岖巯悛悫悭惬愀愆慊憔憩戕戗挈掮揿搴朐杞桤椠楸槭樯樵檎檠欹氍汔淇溱炝犭犰琦琪璩畎癯瞿硗碁碛磬磲祛祺穹筇筌箐"
        "箝箧糗綦綮绮绻缱缲罄羟耆肷芊芑芡芩芪苘茕茜荃荞萁萋葜葺蕖蕲蘧虔虬蚯蛐蛩蛴蜞蜣蜷蜻蝤螓蠼衢衾袷裘褰襁觑謦诎诠诮谯赇跄跫跷蹊辁逑逡遒邛郄銎钤铨锓锖锲"
        "锵镪阒阕阙阡鞒颀骐骞髂鬈鲭鳅鳍鸲麒麴黢黥鼽"
    ),
    "r": "亻仞偌嚅娆嵘朊枘桡榕洳溽濡狨睿禳稔穰箬糅缛肜芮苒荏荛葚蓐蕤薷蚋蚺蝾衽襦蹂轫铷鞣颥饪髯",
    "s": (
        "仨佘倏兕凇剡劭卅厍厮厶叟咝哂唢唰唼啬嗄嗉嗍嗖嗦嗾噻垧埏埘埽塾夙妁姒姗姝娑嬗孀崧嵊嵩弑彡忪悚愫扌挲搠搡摅昇晟桫椹榫槊歃歙殇殳毵毹氵汜沭泗涑涮淞渖溲"
        "滠潲潸澌澍濉炻熵燊燧狩狲狻猞畲疝痧瘙眚眭睃睢瞍矧磉礻祀秫稣穑竦笙笥筮筲簌糁纟纾绱绶缌缫羧耜胂脎腧膻臊舐舢艄艏芟苕荪荽莘莳菘菽蒴蓍蔌薮蛳蛸蜃螋螫蟀"
        "蟮裟觞觫讪诜谂谇谡谥豕贳跚轼邃鄯酾钐铄铈铩铯锶锼闩陞隼霎颡飒飕飧饣馊馓驷骟鲥鲨鲺鳋鳝鸶麝"
    ),
    "t": (
        "乇亠仝佗佟佻倜傥僮啕嗵坨堍婷岹帑庹彖忐忑忒忝恸悌慝抟掭昙暾柁柝梃榻樘橐橦殄氽沱沲洮溏溻滕潼炱焘煺瑭町畋疃砣砼祧窕笤箨粜绨缇羰耥肽茼荑荼莛菟萜葶薹"
        "蜓蜩螗螳裼覃豚趿跆跎逖遢邰郯酡酴醍醣钍钛钽铊铤铴铽锬镗闼阗霆韬餮饕饨骰髫鲐鲦鳎鹈鼍鼗龆"
    ),
    "w": (
        "仵佤倭偎兀刎剜唔囗圩圬妩娓娲婺寤尢崴嵬帏帷幄庑忤怃惘杌汶沩洧浯涠渥炜焐煨牾猥猬玟玮琬璺畹痦痿硪纨绾罔肟脘腽艉芄芴莴菀葳蓊蕹薇蜈蜿诿軎辋迕逶邬鋈闱"
        "阌阢隈隗雯韪骛魍鲔鹉鹜鼯龌"
    ),
    "x": (
        "亵偕僖儇兮冼勖勰呷咻哓唏噱囟埙奚娴嬉屣岘岫峋崤巽庠庥廨徇徙忄恂悻揎撷擤昕暄暹曛曦枭枵柙栩楦榍榭樨橲欷歆氙泫泶洫洵浔浠淅渫渲溆溴漩潇瀣炫煊煦熹燮燹"
        "狎猃獬獯玺瑕璇痃痫皙盱硎硖碹祆禊禧穸筅筱箫籼粞糈绁绡缃缬罅羲翕胥舄舾芎芗苋荀荇荥荨莶菥萱葙葸蓰蓿蕈薤薰藓蚬蜥螅蟋蟓觋诩谑谖貅跣跹踅躞逍遐邂郗酰醑"
        "醯醺鑫铉镟阋陉隰霰顼飨饧饩饷馐馨骁骧髹魈鲞鲟鳕鸺鹇黠鼷"
    ),
    "y": (
        "伛伢佚佾侑俑俣俨偃兖刈刖劓卣厣吆吲呓呦咦咿唷喁喑嘤噫囿圄圉圯垠垭垸埸堙塬墉壅夤夭奕妍妤妪娅媛媵嫣嬴宥岈峄崦崾嵛嶷幺庾廴弈弋徉徭怏怡怿恙恹恽悒愠慵"
        "懿挹掾揄揠揶撄攸於旖昀昱晏晔曜杳柚桠楹樾橼檐欤殒殪毓氤氩氲沅泱洇湮滟滢漪潆瀛瀹炀烊烨焱煜熠熨燠爰爻牖狁狳狺猗猷珧琊琰瑗瑛瑜璎甬疣痍痖瘀瘐瘗瘾瘿癔"
        "眙眢睚砑禺窈窨窬窳竽筠筵箢繇纡纭缢罂罨羿翊翳聿肀肴胤胭腌腴膺臾舁舣芫芸苡茔茚莜莠莸莺菸萦萸蓣蓥薏蚓蚰蚴蛘蜮蜴蝓蝣螈衤觎讠诒谀谒谕谳贻赝轶轺迓迤邕"
        "邺郓郢郾鄞鄢酏酽钇钰钺铕铘铟镒镛镱闫阈阏雩霪靥鞅韫颍餍饔饫饴馀驿鬻魇鱿鳐鳙鸢鹆鹞鹦鹬黝黟鼋鼬鼹龈龉龠"
    ),
    "z": (
        "丶仄仉伫侏俎倬偬冢卮吒咂咤咫哳唑唣啁啧啭喆嘬圳埴夂奘妯姊嫜孳峥崽嵫嶂帙帻幛彘徵忮怍恣惴拶揸搌摭摺撙擢攥斫旃昃昝曌朕杼枳柘栀栉桎桢梓棹楂楱榛槠樽橥"
        "洙浈浞涿渚潴濯炷獐璋瓒甑甾畛疰痄痣瘃瘵眦砟砦碡磔祉祗祚祯禚秭稹窀竺笊笫笮筝箦箴箸簪籀粢粽糌絷纣绉缁缒缜缯缵罾翥耔肫胄胗胙胝腙膣臧舯舳舴芷苎茱荮菹"
        "蓁蕞蚱蛭蜇螽蟑褶觜觯訾诏诤诹诼谘谪谮谵豸贽赀赈赜赭趑趱跖踬踯踵躅躜轵轸轾辄辎迮邾郅鄣鄹酎酢酯錾钊钲铢铮锃锱锺镞镯阼陟陬隹雉颛馔驵驺骓骘髭鲰鲻鳟鸩"
        "鸷鹧麈黹齄龇"
    ),
}
_EXTRA_PINYIN_INITIALS: dict[str, str] = {
    char: initial for initial, chars in _EXTRA_PINYIN_BUCKETS.items() for char in chars
}
POLYPHONIC_INITIALS = {
    "行": "hx",
    "重": "cz",
    "藏": "cz",
    "长": "cz",
    "乐": "ly",
    "厦": "sx",
    "朝": "cz",
    "单": "cs",
    "解": "jx",
    "区": "oq",
    "参": "cs",
    "澄": "cd",
    "传": "cz",
    "曾": "zc",
    "盛": "cs",
    "屏": "bp",
    "莞": "gw",
    "晟": "cs",
    "鹄": "gh",
    "禅": "cs",
    "伽": "jg",
    "茜": "qx",
}


def pinyin_abbr(text: str) -> str:
    if text == "贵州茅台":
        return "gzmt"
    if text == "绿色煤炭":
        return "lsmt"
    result = []
    for char in text:
        if char.isascii():
            result.append(char.lower() if char.isalnum() else "")
            continue
        extra = _EXTRA_PINYIN_INITIALS.get(char)
        if extra:
            result.append(extra)
            continue
        try:
            encoded = char.encode("gb2312")
        except UnicodeEncodeError:
            continue
        if len(encoded) == 2:
            code = encoded[0] * 256 + encoded[1] - 65536
            result.append(
                next((initial for low, high, initial in INITIALS if low <= code <= high), "")
            )
    return "".join(result)


def _pinyin_alias_score(name: str, needle: str) -> int:
    """Match initial alternatives without renaming securities or expanding cache data."""
    if (
        not needle
        or not needle.isascii()
        or not needle.isalnum()
        or not any(char in POLYPHONIC_INITIALS for char in name)
    ):
        return -1
    options = [
        set(initial + POLYPHONIC_INITIALS.get(char, ""))
        for char in name
        if (initial := pinyin_abbr(char))
    ]
    size = len(needle)
    for start in range(len(options) - size + 1):
        if all(char in options[start + index] for index, char in enumerate(needle)):
            return 270 if start == 0 and size == len(options) else 170 if start == 0 else 70
    return -1


def _items(value: dict) -> list[dict]:
    if not isinstance(value, dict):
        raise TypeError("directory_result_invalid")
    raw = value.get("items")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_ITEMS:
        raise ValueError("directory_count_invalid")
    if value.get("total_count", len(raw)) != len(raw):
        raise ValueError("directory_incomplete")
    items = {}
    exchanges = {"SH", "SZ", "BJ"}
    for row in raw:
        if not isinstance(row, dict):
            raise TypeError("directory_item_invalid")
        asset = row.get("asset")
        code = row.get("code")
        name = row.get("name")
        exchange = row.get("exchange")
        if (
            not isinstance(asset, str)
            or not re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", asset)
            or exchange not in exchanges
            or asset != f"{code}.{exchange}"
            or row.get("asset_type") != "stock"
            or not isinstance(name, str)
            or not 1 <= len(name.strip()) <= 120
        ):
            raise ValueError("directory_item_invalid")
        if asset in items:
            raise ValueError("directory_duplicate")
        items[asset] = {
            "asset": asset,
            "code": code,
            "name": name.strip(),
            "exchange": exchange,
            "asset_type": "stock",
            "pinyin_abbr": pinyin_abbr(name.strip()),
        }
    return sorted(items.values(), key=lambda item: item["asset"])


class AssetDirectory:
    """One cache and one refresh task per authenticated user's Store root."""

    provider = "tinysoft"
    validate_items = staticmethod(_items)
    max_bytes = MAX_BYTES

    def __init__(self, root: Path, *, loader, fingerprint, clock=time.time):
        self.root = Path(root) / "asset-directory"
        self.loader, self.fingerprint, self.clock = loader, fingerprint, clock
        self.record = None
        self.task = None
        self.failure = None
        self.retry_at = 0.0
        self.revision = None
        self.closed = False

    @property
    def active(self) -> bool:
        return self.task is not None and not self.task.done()

    def _directory(self, create=False):
        if create:
            self.root.mkdir(mode=0o700, exist_ok=True)
        return os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)

    def _restore(self, revision):
        try:
            parent = self._directory()
        except FileNotFoundError:
            return
        try:
            fd = os.open("index.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > self.max_bytes:
                    raise ValueError("directory_cache_invalid")
                raw = stream.read(self.max_bytes + 1)
            if len(raw) > self.max_bytes:
                raise ValueError("directory_cache_invalid")
            record = json.loads(raw)
            if not isinstance(record, dict):
                raise TypeError("directory_cache_invalid")
            if (
                record.get("fingerprint") == revision
                and record.get("provider") == self.provider
                and type(record.get("loaded_at")) in (int, float)
                and math.isfinite(record["loaded_at"])
            ):
                record["items"] = self.validate_items(record)
                self.record = record
        finally:
            os.close(parent)

    def offline_snapshot(self) -> dict:
        """Read a detached full cache; never refresh or mutate the online search reader."""
        try:
            revision = self.fingerprint()
        except Exception as exc:  # noqa: BLE001 - authorization fails closed
            log.warning("asset_directory_offline_unauthorized", error_type=type(exc).__name__)
            return {
                "items": (),
                "status": "unavailable",
                "digest": None,
                "failure_code": "asset_directory_unauthorized",
            }
        if self.closed:
            return {
                "items": (),
                "status": "unavailable",
                "digest": None,
                "failure_code": "asset_directory_closed",
            }
        reader = AssetDirectory(self.root.parent, loader=None, fingerprint=None, clock=self.clock)
        try:
            reader._restore(revision)
            record = reader.record
            if record is None:
                raise ValueError("asset_directory_missing")
            fresh = 0 <= self.clock() - record["loaded_at"] < TTL
            payload = json.dumps(
                record, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode()
            return {
                "items": tuple(dict(row) for row in record["items"]) if fresh else (),
                "status": "ready" if fresh else "stale",
                "digest": hashlib.sha256(payload).hexdigest(),
                "failure_code": None if fresh else "asset_directory_stale",
            }
        except (OSError, ValueError, TypeError, KeyError) as exc:
            log.warning("asset_directory_offline_unavailable", error_type=type(exc).__name__)
            return {
                "items": (),
                "status": "unavailable",
                "digest": None,
                "failure_code": "asset_directory_cache_unavailable",
            }

    def _persist(self, record):
        payload = json.dumps(record, ensure_ascii=False, allow_nan=False).encode()
        if len(payload) > self.max_bytes:
            raise ValueError("directory_cache_size_limit")
        parent = self._directory(create=True)
        name = ".pending.json"
        created = None
        try:
            fd = os.open(
                name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent
            )
            with os.fdopen(fd, "wb") as stream:
                created = os.fstat(stream.fileno())
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            pending = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISREG(pending.st_mode) or (pending.st_dev, pending.st_ino) != (
                created.st_dev,
                created.st_ino,
            ):
                raise ValueError("directory_pending_identity_changed")
            os.replace(name, "index.json", src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
        finally:
            if created is not None:
                try:
                    pending = os.stat(name, dir_fd=parent, follow_symlinks=False)
                    if stat.S_ISREG(pending.st_mode) and (pending.st_dev, pending.st_ino) == (
                        created.st_dev,
                        created.st_ino,
                    ):
                        os.unlink(name, dir_fd=parent)
                except FileNotFoundError:
                    pass
            os.close(parent)

    async def _refresh(self, revision):
        try:
            value = await self.loader()
            items = self.validate_items(value)
            if self.closed or self.revision != revision or self.fingerprint() != revision:
                raise ValueError("directory_authorization_changed")
            record = {
                "items": items,
                "total_count": len(items),
                "provider": self.provider,
                "as_of": str(value.get("as_of") or "")[:80],
                "retrieved_at": str(value.get("retrieved_at") or "")[:80],
                "limitations": [str(item)[:256] for item in value.get("limitations", [])[:32]],
                "fingerprint": revision,
                "loaded_at": self.clock(),
            }
            if "coverage" in value:
                record["coverage"] = value["coverage"]
            self._persist(record)
            self.record = record
            self.failure = None
            log.info("asset_directory_loaded", count=len(items))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - settle and redact provider failure
            if self.revision != revision:
                return
            if isinstance(exc, PermissionError):
                self.record = None
                self.failure = "asset_directory_unauthorized"
            else:
                self.failure = "asset_directory_load_failed"
            self.retry_at = self.clock() + 30
            log.warning("asset_directory_load_failed", error_type=type(exc).__name__)

    def _snapshot_revision(self, refresh):
        return self.fingerprint()

    def snapshot(self, *, refresh=True) -> dict:
        """Internal authorized view. Only ranked, detached hits may leave this account."""
        active = self.task is not None and not self.task.done()
        try:
            if self.closed:
                raise ValueError("asset_directory_closed")
            revision = self._snapshot_revision(refresh)
        except Exception as exc:  # noqa: BLE001 - any authorization failure hides the cache
            self.record = self.revision = None
            log.warning("asset_directory_authorization_failed", error_type=type(exc).__name__)
            return {
                "items": [],
                "status": "unavailable",
                "total_count": 0,
                "failure_code": "asset_directory_unauthorized",
                "provider": self.provider,
                "limitations": [],
            }
        if revision != self.revision:
            self.record = None
            self.revision = revision
            self.failure = None
            self.retry_at = 0
            try:
                self._restore(revision)
            except (OSError, ValueError, TypeError) as exc:
                log.warning("asset_directory_cache_read_failed", error_type=type(exc).__name__)
        fresh = self.record is not None and 0 <= self.clock() - self.record["loaded_at"] < TTL
        if (
            refresh
            and not fresh
            and not self.closed
            and not active
            and self.clock() >= self.retry_at
        ):
            self.task = asyncio.create_task(self._refresh(revision), name="asset-directory-load")
        record: dict[str, Any] = self.record or {}
        return {
            "items": record.get("items", []),
            "status": (
                "ready"
                if fresh
                else (
                    "stale"
                    if self.record
                    else "loading" if self.task and not self.task.done() else "error"
                )
            ),
            "total_count": record.get("total_count", 0),
            "coverage": record.get("coverage"),
            "provider": self.provider,
            "as_of": record.get("as_of"),
            "retrieved_at": record.get("retrieved_at"),
            "limitations": list(record.get("limitations", [])),
            "failure_code": self.failure,
        }

    def search(self, query: str, limit: int = 20) -> dict:
        if (
            not isinstance(query, str)
            or len(query) > 80
            or type(limit) is not int
            or not 1 <= limit <= 50
        ):
            raise ValueError("asset_search_parameters_invalid")
        result = self.snapshot()
        hits = ranked_hits(result["items"], query)
        result.update(items=[dict(item) for _, item in hits[:limit]], matched_count=len(hits))
        return result

    async def wait(self):
        if self.task:
            await asyncio.shield(self.task)

    async def close(self):
        self.closed = True
        # Provider cancellation must not turn a real SDK Future into apparent idle.
        if self.task:
            await asyncio.gather(self.task, return_exceptions=True)


def ranked_hits(items, query):
    """Rank the complete selected universe before applying the consumer limit."""
    needle = query.strip().casefold()
    hk = re.fullmatch(r"(?:hk)?([0-9]{1,5})(?:\.hk)?", needle)
    hk_code = hk[1].zfill(5) if hk else None
    matches = []
    for item in items:
        code = item["code"].casefold()
        asset = item["asset"].casefold()
        if not needle:
            score = 0
        elif needle in (asset, code):
            score = 320 if needle == asset else 300
        elif item.get("market") == "HK" and item["asset_type"] == "stock" and code == hk_code:
            score = 299
        else:
            fields = (
                code,
                asset,
                item["name"].casefold(),
                item["pinyin_abbr"],
                *(alias.casefold() for alias in item.get("aliases", ())),
            )
            score = max(
                (
                    (300 if needle == field else 200 if field.startswith(needle) else 100)
                    - min(index, 4) * 10
                    for index, field in enumerate(fields)
                    if needle in field
                ),
                default=-1,
            )
            # An issuer stem beats longer prefixes, but never an exact ticker or name.
            if (
                0 <= score < 259
                and item.get("market") == "US"
                and item["asset_type"] == "stock"
                and any(
                    field.startswith(needle)
                    and field[len(needle) :] in (" inc.", " inc", ", inc.", ", inc", " corporation")
                    for field in (fields[2], *fields[4:])
                )
            ):
                score = 259
            if score < 270:
                score = max(score, _pinyin_alias_score(item["name"], needle))
        if score >= 0:
            matches.append((score, item))
    matches.sort(key=lambda pair: (-pair[0], pair[1]["asset"]))
    return matches
