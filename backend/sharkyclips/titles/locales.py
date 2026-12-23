"""1.2.99: the safe titles of every content language, and a check that a text is in the language asked for.

Before 1.2.99 the safe (event / moment) titles existed only in Turkish and English, so a Spanish, German,
Japanese ... project silently got English titles whenever the AI's titles were dropped. Every language now
has its own hand-written heads (first person, short, CAPITALS; {c} = the champion / agent, used only when
there is one). Game words players use in every language (PENTAKILL, BARON, ACE, SHUTDOWN, OUTPLAY, KILL)
stay as they are. Turkish keeps its richer tables in quality.py (heads + tails + "what happens" titles).

wrong_language(): the AI sometimes answers in English when it was asked for another language (its
instructions are English). Non-Latin languages (ar, ru, zh, ja) need their own script; Latin ones are
checked word by word against word frequencies: a text whose words are common English but rare in the
target language is refused, then written again, and in the end replaced by safe titles of that language.
"""

from __future__ import annotations

import re

# event key -> heads (the dict order of quality.EVENT_TITLES_TR is the strength order)
EVENT_TITLES: dict[str, dict[str, list[str]]] = {
    "es": {
        "lol_pentakill": ["¡PENTAKILL CON {c}!", "¡LOS CINCO CAYERON!", "¡PENTAKILL! ¡ME LOS LLEVÉ A TODOS!"],
        "lol_quadrakill": ["¡QUADRA KILL CON {c}!", "¡A UNO DEL PENTA!", "¡CUATRO EN SEGUNDOS!"],
        "lol_triplekill": ["¡TRIPLE KILL CON {c}!", "¡TRES EN SEGUNDOS!", "¡TRIPLE KILL!"],
        "lol_doublekill": ["¡DOUBLE KILL CON {c}!", "¡DOS DE UNA VEZ!", "¡DOUBLE KILL!"],
        "lol_ace": ["¡ACE! ¡EQUIPO BORRADO!", "¡NO QUEDÓ NADIE!", "¡HICIMOS ACE!"],
        "lol_shutdown": ["¡SHUTDOWN CON {c}!", "¡ME LLEVÉ LA RECOMPENSA!"],
        "lol_first_blood": ["¡PRIMERA SANGRE CON {c}!", "¡LA PRIMERA SANGRE ES MÍA!"],
        "lol_baron_steal": ["¡ROBAMOS EL BARÓN!", "¡BARÓN ROBADO EN EL ÚLTIMO SEGUNDO!"],
        "lol_dragon_steal": ["¡ROBAMOS EL DRAGÓN!", "¡DRAGÓN ROBADO!"],
        "lol_baron": ["¡TOMAMOS EL BARÓN!", "¡EL BARÓN ES NUESTRO!"],
        "lol_victory": ["¡GANAMOS LA PARTIDA!", "¡VICTORIA!"],
        "lol_defeat": ["¡PERDIMOS LA PARTIDA!"],
        "outplay": ["¡OUTPLAY CON {c}!", "¡QUÉ JUGADA!"],
        "solo_kill": ["¡SOLO KILL CON {c}!", "¡LO GANÉ EN UNO CONTRA UNO!"],
        "tower_dive": ["¡NOS METIMOS BAJO TORRE!", "¡CAOS BAJO LA TORRE!"],
    },
    "pt": {
        "lol_pentakill": ["PENTAKILL COM {c}!", "OS CINCO CAÍRAM!", "PENTAKILL! PEGUEI TODOS!"],
        "lol_quadrakill": ["QUADRA KILL COM {c}!", "FALTOU UM PARA O PENTA!", "QUATRO EM SEGUNDOS!"],
        "lol_triplekill": ["TRIPLE KILL COM {c}!", "TRÊS EM SEGUNDOS!", "TRIPLE KILL!"],
        "lol_doublekill": ["DOUBLE KILL COM {c}!", "DOIS DE UMA VEZ!", "DOUBLE KILL!"],
        "lol_ace": ["ACE! TIME INTEIRO ELIMINADO!", "NÃO SOBROU NINGUÉM!", "FIZEMOS O ACE!"],
        "lol_shutdown": ["SHUTDOWN COM {c}!", "PEGUEI A RECOMPENSA!"],
        "lol_first_blood": ["PRIMEIRO SANGUE COM {c}!", "O PRIMEIRO SANGUE É MEU!"],
        "lol_baron_steal": ["ROUBAMOS O BARÃO!", "BARÃO ROUBADO NO ÚLTIMO SEGUNDO!"],
        "lol_dragon_steal": ["ROUBAMOS O DRAGÃO!", "DRAGÃO ROUBADO!"],
        "lol_baron": ["PEGAMOS O BARÃO!", "O BARÃO É NOSSO!"],
        "lol_victory": ["GANHAMOS A PARTIDA!", "VITÓRIA!"],
        "lol_defeat": ["PERDEMOS A PARTIDA!"],
        "outplay": ["OUTPLAY COM {c}!", "QUE JOGADA!"],
        "solo_kill": ["SOLO KILL COM {c}!", "GANHEI NO UM CONTRA UM!"],
        "tower_dive": ["MERGULHAMOS NA TORRE!", "CAOS DEBAIXO DA TORRE!"],
    },
    "de": {
        "lol_pentakill": ["PENTAKILL MIT {c}!", "ALLE FÜNF SIND GEFALLEN!", "PENTAKILL! ICH HABE ALLE GEHOLT!"],
        "lol_quadrakill": ["QUADRA KILL MIT {c}!", "EINER FEHLTE ZUM PENTA!", "VIER IN SEKUNDEN!"],
        "lol_triplekill": ["TRIPLE KILL MIT {c}!", "DREI IN SEKUNDEN!", "TRIPLE KILL!"],
        "lol_doublekill": ["DOUBLE KILL MIT {c}!", "ZWEI AUF EINMAL!", "DOUBLE KILL!"],
        "lol_ace": ["ACE! DAS GANZE TEAM IST WEG!", "KEINER IST MEHR ÜBRIG!", "WIR HABEN DAS ACE!"],
        "lol_shutdown": ["SHUTDOWN MIT {c}!", "ICH HABE DAS KOPFGELD GEHOLT!"],
        "lol_first_blood": ["FIRST BLOOD MIT {c}!", "DAS ERSTE BLUT GEHÖRT MIR!"],
        "lol_baron_steal": ["WIR HABEN BARON GEKLAUT!", "BARON IN LETZTER SEKUNDE GEKLAUT!"],
        "lol_dragon_steal": ["WIR HABEN DEN DRACHEN GEKLAUT!", "DRACHE GEKLAUT!"],
        "lol_baron": ["WIR HABEN BARON GEHOLT!", "BARON GEHÖRT UNS!"],
        "lol_victory": ["WIR HABEN GEWONNEN!", "SIEG!"],
        "lol_defeat": ["WIR HABEN VERLOREN!"],
        "outplay": ["OUTPLAY MIT {c}!", "WAS FÜR EIN ZUG!"],
        "solo_kill": ["SOLO KILL MIT {c}!", "IM EINS GEGEN EINS GEWONNEN!"],
        "tower_dive": ["UNTER DEM TURM ERWISCHT!", "KAMPF UNTER DEM TURM!"],
    },
    "fr": {
        "lol_pentakill": ["PENTAKILL AVEC {c}!", "LES CINQ SONT TOMBÉS!", "PENTAKILL! JE LES AI TOUS EUS!"],
        "lol_quadrakill": ["QUADRA KILL AVEC {c}!", "À UN KILL DU PENTA!", "QUATRE EN QUELQUES SECONDES!"],
        "lol_triplekill": ["TRIPLE KILL AVEC {c}!", "TROIS EN QUELQUES SECONDES!", "TRIPLE KILL!"],
        "lol_doublekill": ["DOUBLE KILL AVEC {c}!", "DEUX EN MÊME TEMPS!", "DOUBLE KILL!"],
        "lol_ace": ["ACE! ÉQUIPE RASÉE!", "IL NE RESTE PERSONNE!", "ACE POUR NOTRE ÉQUIPE!"],
        "lol_shutdown": ["SHUTDOWN AVEC {c}!", "LA PRIME EST POUR MOI!"],
        "lol_first_blood": ["PREMIER SANG AVEC {c}!", "LE PREMIER SANG EST POUR MOI!"],
        "lol_baron_steal": ["ON A VOLÉ LE BARON!", "BARON VOLÉ À LA DERNIÈRE SECONDE!"],
        "lol_dragon_steal": ["ON A VOLÉ LE DRAGON!", "DRAGON VOLÉ!"],
        "lol_baron": ["ON A PRIS LE BARON!", "LE BARON EST À NOUS!"],
        "lol_victory": ["ON A GAGNÉ LA PARTIE!", "VICTOIRE!"],
        "lol_defeat": ["ON A PERDU LA PARTIE!"],
        "outplay": ["OUTPLAY AVEC {c}!", "QUELLE ACTION!"],
        "solo_kill": ["SOLO KILL AVEC {c}!", "GAGNÉ EN UN CONTRE UN!"],
        "tower_dive": ["PLONGEON SOUS LA TOUR!", "COMBAT SOUS LA TOUR!"],
    },
    "hu": {  # "{c} KARAKTERREL": a name never takes a Hungarian suffix (vowel harmony)
        "lol_pentakill": ["PENTAKILL {c} KARAKTERREL!", "MIND AZ ÖTÖT LESZEDTEM!", "PENTAKILL! MINDENKIT ELVITTEM!"],
        "lol_quadrakill": ["QUADRA KILL {c} KARAKTERREL!", "EGY HIÁNYZOTT A PENTÁHOZ!", "NÉGY KILL MÁSODPERCEK ALATT!"],
        "lol_triplekill": ["TRIPLE KILL {c} KARAKTERREL!", "HÁROM KILL MÁSODPERCEK ALATT!", "TRIPLE KILL!"],
        "lol_doublekill": ["DOUBLE KILL {c} KARAKTERREL!", "KETTŐT EGYSZERRE!", "DOUBLE KILL!"],
        "lol_ace": ["ACE! AZ EGÉSZ CSAPATUK ELESETT!", "SENKI SEM MARADT!", "MEGVAN AZ ACE!"],
        "lol_shutdown": ["SHUTDOWN {c} KARAKTERREL!", "ENYÉM LETT A VÉRDÍJ!"],
        "lol_first_blood": ["FIRST BLOOD {c} KARAKTERREL!", "AZ ELSŐ VÉR AZ ENYÉM!"],
        "lol_baron_steal": ["ELLOPTUK A BARONT!", "AZ UTOLSÓ PILLANATBAN LOPTUK EL A BARONT!"],
        "lol_dragon_steal": ["ELLOPTUK A SÁRKÁNYT!", "SÁRKÁNYLOPÁS!"],
        "lol_baron": ["MEGVAN A BARON!", "A BARON A MIÉNK!"],
        "lol_victory": ["MEGNYERTÜK A MECCSET!", "GYŐZELEM!"],
        "lol_defeat": ["ELVESZTETTÜK A MECCSET!"],
        "outplay": ["OUTPLAY {c} KARAKTERREL!", "MICSODA HÚZÁS!"],
        "solo_kill": ["SOLO KILL {c} KARAKTERREL!", "EGY AZ EGY ELLEN NYERTEM!"],
        "tower_dive": ["BEMENTÜNK A TORONY ALÁ!", "HARC A TORONY ALATT!"],
    },
    "pl": {  # "JAKO {c}": the name stays in the nominative
        "lol_pentakill": ["PENTAKILL JAKO {c}!", "WSZYSCY PIĘCIU PADLI!", "PENTAKILL! ZABRAŁEM WSZYSTKICH!"],
        "lol_quadrakill": ["QUADRA KILL JAKO {c}!", "ZABRAKŁO JEDNEGO DO PENTY!", "CZTERECH W KILKA SEKUND!"],
        "lol_triplekill": ["TRIPLE KILL JAKO {c}!", "TRZECH W KILKA SEKUND!", "TRIPLE KILL!"],
        "lol_doublekill": ["DOUBLE KILL JAKO {c}!", "DWÓCH NARAZ!", "DOUBLE KILL!"],
        "lol_ace": ["ACE! CAŁA DRUŻYNA WYCZYSZCZONA!", "NIKT NIE ZOSTAŁ!", "MAMY ACE!"],
        "lol_shutdown": ["SHUTDOWN JAKO {c}!", "ZGARNĄŁEM NAGRODĘ!"],
        "lol_first_blood": ["PIERWSZA KREW JAKO {c}!", "PIERWSZA KREW JEST MOJA!"],
        "lol_baron_steal": ["UKRADLIŚMY BARONA!", "BARON SKRADZIONY W OSTATNIEJ SEKUNDZIE!"],
        "lol_dragon_steal": ["UKRADLIŚMY SMOKA!", "SMOK SKRADZIONY!"],
        "lol_baron": ["WZIĘLIŚMY BARONA!", "BARON JEST NASZ!"],
        "lol_victory": ["WYGRALIŚMY MECZ!", "ZWYCIĘSTWO!"],
        "lol_defeat": ["PRZEGRALIŚMY MECZ!"],
        "outplay": ["OUTPLAY JAKO {c}!", "CO ZA ZAGRANIE!"],
        "solo_kill": ["SOLO KILL JAKO {c}!", "WYGRAŁEM JEDEN NA JEDNEGO!"],
        "tower_dive": ["WESZLIŚMY POD WIEŻĘ!", "WALKA POD WIEŻĄ!"],
    },
    "ru": {
        "lol_pentakill": ["ПЕНТАКИЛЛ НА {c}!", "ВСЕ ПЯТЕРО ЛЕГЛИ!", "ПЕНТАКИЛЛ! ЗАБРАЛ ВСЕХ!"],
        "lol_quadrakill": ["КВАДРАКИЛЛ НА {c}!", "ДО ПЕНТЫ НЕ ХВАТИЛО ОДНОГО!", "ЧЕТВЕРО ЗА СЕКУНДЫ!"],
        "lol_triplekill": ["ТРИПЛ КИЛЛ НА {c}!", "ТРОЕ ЗА СЕКУНДЫ!", "ТРИПЛ КИЛЛ!"],
        "lol_doublekill": ["ДАБЛ КИЛЛ НА {c}!", "ДВОЕ СРАЗУ!", "ДАБЛ КИЛЛ!"],
        "lol_ace": ["ЭЙС! ВСЯ КОМАНДА ПАЛА!", "НИКОГО НЕ ОСТАЛОСЬ!", "МЫ СДЕЛАЛИ ЭЙС!"],
        "lol_shutdown": ["ШАТДАУН НА {c}!", "ЗАБРАЛ НАГРАДУ ЗА ГОЛОВУ!"],
        "lol_first_blood": ["ПЕРВАЯ КРОВЬ НА {c}!", "ПЕРВАЯ КРОВЬ МОЯ!"],
        "lol_baron_steal": ["МЫ УКРАЛИ БАРОНА!", "БАРОН УКРАДЕН В ПОСЛЕДНЮЮ СЕКУНДУ!"],
        "lol_dragon_steal": ["МЫ УКРАЛИ ДРАКОНА!", "ДРАКОН УКРАДЕН!"],
        "lol_baron": ["МЫ ВЗЯЛИ БАРОНА!", "БАРОН НАШ!"],
        "lol_victory": ["МЫ ВЫИГРАЛИ ИГРУ!", "ПОБЕДА!"],
        "lol_defeat": ["МЫ ПРОИГРАЛИ ИГРУ!"],
        "outplay": ["АУТПЛЕЙ НА {c}!", "ВОТ ЭТО ХОД!"],
        "solo_kill": ["СОЛО КИЛЛ НА {c}!", "ВЫИГРАЛ ОДИН НА ОДИН!"],
        "tower_dive": ["НЫРНУЛИ ПОД БАШНЮ!", "БОЙ ПОД БАШНЕЙ!"],
    },
    "ar": {
        "lol_pentakill": ["بنتاكيل مع {c}!", "أسقطت الخمسة كلهم!", "بنتاكيل! أخذتهم جميعًا!"],
        "lol_quadrakill": ["كوادرا كيل مع {c}!", "ينقصني واحد للبنتا!", "أربعة في ثوانٍ!"],
        "lol_triplekill": ["تريبل كيل مع {c}!", "ثلاثة في ثوانٍ!", "تريبل كيل!"],
        "lol_doublekill": ["دبل كيل مع {c}!", "اثنان دفعة واحدة!", "دبل كيل!"],
        "lol_ace": ["إيس! الفريق كله سقط!", "لم يبقَ أحد!", "حققنا الإيس!"],
        "lol_shutdown": ["شات داون مع {c}!", "أخذت المكافأة!"],
        "lol_first_blood": ["الدم الأول مع {c}!", "الدم الأول لي!"],
        "lol_baron_steal": ["سرقنا البارون!", "سرقنا البارون في آخر ثانية!"],
        "lol_dragon_steal": ["سرقنا التنين!", "التنين صار لنا!"],
        "lol_baron": ["أخذنا البارون!", "البارون لنا!"],
        "lol_victory": ["فزنا بالمباراة!", "انتصار!"],
        "lol_defeat": ["خسرنا المباراة!"],
        "outplay": ["أوت بلاي مع {c}!", "يا لها من حركة!"],
        "solo_kill": ["سولو كيل مع {c}!", "فزت واحد ضد واحد!"],
        "tower_dive": ["دخلنا تحت البرج!", "قتال تحت البرج!"],
    },
    "zh": {
        "lol_pentakill": ["{c}五杀！", "五个全被我拿下！", "五杀！一个不留！"],
        "lol_quadrakill": ["{c}四杀！", "差一个就五杀了！", "几秒内连拿四杀！"],
        "lol_triplekill": ["{c}三杀！", "几秒内三杀！", "三杀！"],
        "lol_doublekill": ["{c}双杀！", "一次带走两个！", "双杀！"],
        "lol_ace": ["团灭！对面一个不剩！", "对面全军覆没！", "我们打出了团灭！"],
        "lol_shutdown": ["{c}终结赏金！", "赏金被我拿走了！"],
        "lol_first_blood": ["{c}拿下一血！", "一血是我的！"],
        "lol_baron_steal": ["我们抢到了大龙！", "最后一秒抢下大龙！"],
        "lol_dragon_steal": ["我们抢到了小龙！", "小龙被我们抢了！"],
        "lol_baron": ["我们拿下了大龙！", "大龙是我们的！"],
        "lol_victory": ["我们赢了！", "胜利！"],
        "lol_defeat": ["这把我们输了！"],
        "outplay": ["{c}极限反杀！", "这操作太秀了！"],
        "solo_kill": ["{c}单杀！", "一对一单杀！"],
        "tower_dive": ["我们越塔了！", "塔下大乱斗！"],
    },
    "ja": {
        "lol_pentakill": ["{c}でペンタキル！", "5人全員倒した！", "ペンタキル！全員持っていった！"],
        "lol_quadrakill": ["{c}でクアドラキル！", "ペンタまであと1人！", "数秒で4人撃破！"],
        "lol_triplekill": ["{c}でトリプルキル！", "数秒で3人撃破！", "トリプルキル！"],
        "lol_doublekill": ["{c}でダブルキル！", "2人同時に倒した！", "ダブルキル！"],
        "lol_ace": ["エース！敵チーム全滅！", "誰も残っていない！", "エースを取った！"],
        "lol_shutdown": ["{c}でシャットダウン！", "賞金をいただいた！"],
        "lol_first_blood": ["{c}でファーストブラッド！", "ファーストブラッドは俺のもの！"],
        "lol_baron_steal": ["バロンをスティールした！", "最後の1秒でバロンを奪った！"],
        "lol_dragon_steal": ["ドラゴンをスティールした！", "ドラゴンを奪った！"],
        "lol_baron": ["バロンを取った！", "バロンは俺たちのもの！"],
        "lol_victory": ["試合に勝った！", "勝利！"],
        "lol_defeat": ["試合に負けた！"],
        "outplay": ["{c}でアウトプレイ！", "なんてプレイだ！"],
        "solo_kill": ["{c}でソロキル！", "1対1で倒した！"],
        "tower_dive": ["タワー下に突っ込んだ！", "タワー下で大混戦！"],
    },
}

MOMENT_TITLES: dict[str, dict[str, list[str]]] = {
    "es": {"fail": ["¡MORÍ DE LA NADA!", "¿CÓMO MORÍ AHÍ?"], "funny": ["¡NO PODÍAMOS PARAR DE REÍR!", "¡ESTO ES DEMASIADO GRACIOSO!"],
           "skill": ["¡QUÉ JUGADA!", "¡JUGADÓN CON {c}!"], "exciting": ["¡LA PELEA EXPLOTÓ!", "¡EMPEZÓ LA PELEA DE EQUIPOS!"],
           "emotional": ["¡ESTO ME DOLIÓ!", "¡NO ME LO ESPERABA!"], "rage": ["¡PERDÍ LA PACIENCIA!", "¡ESTE JUEGO ME VUELVE LOCO!"],
           "other": ["¡TIENES QUE VER ESTO!", "¡MÍRALO HASTA EL FINAL!", "¿QUÉ ACABA DE PASAR?", "¡ESTE MOMENTO!"]},
    "pt": {"fail": ["MORRI DO NADA!", "COMO EU MORRI ALI?!"], "funny": ["NÃO CONSEGUIMOS PARAR DE RIR!", "ISSO É ENGRAÇADO DEMAIS!"],
           "skill": ["QUE JOGADA!", "JOGADAÇA COM {c}!"], "exciting": ["A LUTA EXPLODIU!", "COMEÇOU A LUTA EM EQUIPE!"],
           "emotional": ["ISSO DOEU!", "EU NÃO ESPERAVA ISSO!"], "rage": ["PERDI A PACIÊNCIA!", "ESSE JOGO ME DEIXA LOUCO!"],
           "other": ["VOCÊ PRECISA VER ISSO!", "ASSISTA ATÉ O FINAL!", "O QUE ACABOU DE ACONTECER?!", "ESSE MOMENTO!"]},
    "de": {"fail": ["AUS DEM NICHTS GESTORBEN!", "WIE BIN ICH DA GESTORBEN?!"], "funny": ["WIR KONNTEN NICHT AUFHÖREN ZU LACHEN!", "DAS IST ZU LUSTIG!"],
           "skill": ["WAS FÜR EIN ZUG!", "STARKER ZUG MIT {c}!"], "exciting": ["DER KAMPF IST EXPLODIERT!", "TEAMFIGHT GESTARTET!"],
           "emotional": ["DAS HAT WEHGETAN!", "DAMIT HABE ICH NICHT GERECHNET!"], "rage": ["MIR REICHT ES!", "DIESES SPIEL MACHT MICH WAHNSINNIG!"],
           "other": ["DAS MUSST DU SEHEN!", "SCHAU BIS ZUM ENDE!", "WAS IST DA GERADE PASSIERT?!", "DIESER MOMENT!"]},
    "fr": {"fail": ["MORT DE NULLE PART!", "COMMENT JE SUIS MORT LÀ?!"], "funny": ["ON A EXPLOSÉ DE RIRE!", "TROP DRÔLE CE MOMENT!"],
           "skill": ["QUELLE ACTION!", "GROSSE ACTION AVEC {c}!"], "exciting": ["LE COMBAT A EXPLOSÉ!", "LE TEAMFIGHT COMMENCE!"],
           "emotional": ["ÇA FAIT MAL!", "JE NE M'Y ATTENDAIS PAS!"], "rage": ["JE PERDS PATIENCE!", "CE JEU ME REND FOU!"],
           "other": ["TU DOIS VOIR ÇA!", "REGARDE JUSQU'À LA FIN!", "QU'EST-CE QUI VIENT DE SE PASSER?!", "CE MOMENT!"]},
    "hu": {"fail": ["A SEMMIBŐL HALTAM MEG!", "HOGY HALTAM MEG OTT?!"], "funny": ["NEM BÍRTUK ABBAHAGYNI A NEVETÉST!", "EZ TÚL VICCES!"],
           "skill": ["MICSODA HÚZÁS!", "ELKÉPESZTŐ JÁTÉK {c} KARAKTERREL!"], "exciting": ["ELSZABADULT A HARC!", "KEZDŐDIK A CSAPATHARC!"],
           "emotional": ["EZ FÁJT!", "EZT NEM VÁRTAM!"], "rage": ["ELFOGYOTT A TÜRELMEM!", "EZ A JÁTÉK MEGŐRJÍT!"],
           "other": ["EZT LÁTNOD KELL!", "NÉZD MEG A VÉGÉIG!", "MI TÖRTÉNT ITT?!", "EZ A PILLANAT!"]},
    "pl": {"fail": ["ZGINĄŁEM ZNIKĄD!", "JAK JA TAM ZGINĄŁEM?!"], "funny": ["NIE MOGLIŚMY PRZESTAĆ SIĘ ŚMIAĆ!", "TO JEST ZA ŚMIESZNE!"],
           "skill": ["CO ZA ZAGRANIE!", "ŚWIETNA AKCJA JAKO {c}!"], "exciting": ["WALKA WYBUCHŁA!", "ZACZĘŁA SIĘ WALKA DRUŻYNOWA!"],
           "emotional": ["TO ZABOLAŁO!", "NIE SPODZIEWAŁEM SIĘ TEGO!"], "rage": ["SKOŃCZYŁA MI SIĘ CIERPLIWOŚĆ!", "TA GRA DOPROWADZA MNIE DO SZAŁU!"],
           "other": ["MUSISZ TO ZOBACZYĆ!", "OBEJRZYJ DO KOŃCA!", "CO SIĘ WŁAŚNIE STAŁO?!", "TEN MOMENT!"]},
    "ru": {"fail": ["УМЕР НА РОВНОМ МЕСТЕ!", "КАК Я ТАМ УМЕР?!"], "funny": ["МЫ НЕ МОГЛИ ПЕРЕСТАТЬ СМЕЯТЬСЯ!", "ЭТО СЛИШКОМ СМЕШНО!"],
           "skill": ["ВОТ ЭТО ХОД!", "КРАСИВАЯ ИГРА НА {c}!"], "exciting": ["БОЙ ВСПЫХНУЛ!", "НАЧАЛСЯ КОМАНДНЫЙ БОЙ!"],
           "emotional": ["ЭТО БЫЛО БОЛЬНО!", "ТАКОГО Я НЕ ОЖИДАЛ!"], "rage": ["МОЁ ТЕРПЕНИЕ ЛОПНУЛО!", "ЭТА ИГРА СВОДИТ МЕНЯ С УМА!"],
           "other": ["ЭТО НАДО ВИДЕТЬ!", "СМОТРИ ДО КОНЦА!", "ЧТО СЕЙЧАС ПРОИЗОШЛО?!", "ВОТ ЭТОТ МОМЕНТ!"]},
    "ar": {"fail": ["مت من العدم!", "كيف مت هناك؟!"], "funny": ["لم نستطع التوقف عن الضحك!", "هذا مضحك جدًا!"],
           "skill": ["يا لها من حركة!", "لعب رائع مع {c}!"], "exciting": ["القتال اشتعل!", "بدأ القتال الجماعي!"],
           "emotional": ["هذا مؤلم!", "لم أتوقع هذا!"], "rage": ["نفد صبري!", "هذه اللعبة ستجنني!"],
           "other": ["يجب أن ترى هذا!", "شاهد حتى النهاية!", "ماذا حدث للتو؟!", "هذه اللحظة!"]},
    "zh": {"fail": ["莫名其妙就死了！", "我怎么就死了？！"], "funny": ["我们笑得停不下来！", "这也太好笑了！"],
           "skill": ["这操作太秀了！", "{c}神操作！"], "exciting": ["团战一触即发！", "场面彻底失控！"],
           "emotional": ["这一下太痛了！", "完全没想到！"], "rage": ["我忍不了了！", "这游戏要把我逼疯了！"],
           "other": ["这一定要看！", "一定要看到最后！", "刚刚发生了什么？！", "就是这一刻！"]},
    "ja": {"fail": ["いきなり死んだ！", "なんでそこで死ぬの？！"], "funny": ["笑いが止まらなかった！", "これは面白すぎる！"],
           "skill": ["なんてプレイだ！", "{c}で神プレイ！"], "exciting": ["戦いが一気に始まった！", "集団戦が始まった！"],
           "emotional": ["これは痛かった！", "これは予想外だった"], "rage": ["もう我慢できない！", "このゲームおかしいって！"],
           "other": ["これは見てほしい！", "最後まで見て！", "今何が起きた？！", "この瞬間！"]},
}

# YouTube tags in the content language (the game's name is put in front): what people search for
TAG_PHRASES: dict[str, list[str]] = {
    "en": ["{game} funny moments", "{game} highlights", "{game} gameplay"],
    "tr": ["{game} komik anlar", "{game} en iyi anlar", "{game} türkçe"],
    "es": ["{game} momentos divertidos", "{game} mejores jugadas", "{game} en español"],
    "pt": ["{game} momentos engraçados", "{game} melhores jogadas", "{game} em português"],
    "de": ["{game} lustige momente", "{game} beste momente", "{game} deutsch"],
    "fr": ["{game} moments drôles", "{game} meilleures actions", "{game} en français"],
    "hu": ["{game} vicces pillanatok", "{game} legjobb pillanatok", "{game} magyarul"],
    "pl": ["{game} śmieszne momenty", "{game} najlepsze akcje", "{game} po polsku"],
    "ru": ["{game} смешные моменты", "{game} лучшие моменты", "{game} на русском"],
    "ar": ["{game} لحظات مضحكة", "{game} أفضل اللقطات", "{game} بالعربي"],
    "zh": ["{game} 搞笑时刻", "{game} 精彩集锦", "{game} 中文"],
    "ja": ["{game} 面白い場面", "{game} 神プレイ集", "{game} 日本語"],
}
# words that tie a tag to ONE language community ("lol türkçe"): never in another language's tags
LANG_MARKERS = {"tr": re.compile(r"\b(türkçe|türkiye|turkce|turkiye|tr)\b", re.I)}


def events(lang: str) -> dict[str, list[str]]:
    return EVENT_TITLES.get(lang) or {}


def moments(lang: str) -> dict[str, list[str]]:
    return MOMENT_TITLES.get(lang) or {}


def generic(lang: str) -> list[str]:
    return list((MOMENT_TITLES.get(lang) or {}).get("other") or [])


def foreign_tag(tag: str, lang: str) -> bool:
    """A tag made for another language's viewers ("lol türkçe" in a Spanish clip)."""
    return any(lg != lang and rx.search(tag) for lg, rx in LANG_MARKERS.items())


# ------------------------------------------------------------------ is it in the right language?

SCRIPTS = {"ar": re.compile(r"[؀-ۿ]"), "ru": re.compile(r"[Ѐ-ӿ]"),
           "zh": re.compile(r"[一-鿿]"), "ja": re.compile(r"[぀-ヿ一-鿿]")}
OTHER_SCRIPTS = re.compile(r"[؀-ۿЀ-ӿ぀-ヿ一-鿿]")
LATIN = {"en", "tr", "es", "pt", "de", "fr", "hu", "pl"}
EN_COMMON = 3.2      # a word this common in English ...
GAP = 1.2            # ... and this much rarer in the target language counts as English (web text in every
#                      language is full of English, so English words are never rare there: only RARER)
NATIVE_GAP = 0.3     # a word about as common in the target language as in English counts for the target
# gamer words every community uses (never a sign of English)
SHARED = {"kill", "kills", "penta", "pentakill", "quadra", "triple", "double", "ace", "baron", "shutdown", "outplay",
          "solo", "first", "blood", "gank", "ult", "ulti", "combo", "clutch", "noob", "gg", "ez", "op", "mvp",
          "shorts", "lol", "dive", "elo", "carry", "support", "jungle", "mid", "top", "adc", "bot", "lane", "skin",
          "stream", "streamer", "game", "boss", "headshot", "ok", "okay", "wow", "omg"}


def _words(text: str) -> list[str]:
    text = re.sub(r"(?<![\w#])#[^\s#]+", " ", text or "")  # hashtags are names, not sentences
    return re.findall(r"[^\W\d_]{3,}", text)


def english_words(text: str, lang: str, allowed=()) -> tuple[list[str], int]:
    """(words that read as English, words that read as the target language) of a Latin-script text."""
    from . import lexicon

    ok = {str(a).casefold() for a in allowed or ()}
    eng: list[str] = []
    native = 0
    for w in _words(text):
        low = lexicon.lower(w, lang)
        if low.casefold() in ok or low in SHARED:
            continue
        zt, ze = lexicon.zipf(low, lang), lexicon.zipf(low, "en")
        if ze >= EN_COMMON and ze - zt >= GAP:
            eng.append(w)
        elif zt >= 1.0 and zt >= ze - NATIVE_GAP:
            native += 1
    return eng, native


def wrong_language(text: str, lang: str, allowed=()) -> bool:
    """True when `text` is clearly not written in `lang` (English instead, or the wrong script).
    Unsure (short texts, names only, no word list): False, the other checks decide."""
    from . import lexicon

    body = re.sub(r"(?<![\w#])#[^\s#]+", " ", text or "")
    if lang in SCRIPTS:
        letters = re.findall(r"[^\W\d_]", body)
        if not letters:
            return False
        if SCRIPTS[lang].search(body):
            return False
        # names (VIKTOR) or game words alone are fine; a Latin sentence is not
        latin = [w for w in _words(body) if w.casefold() not in SHARED
                 and w.casefold() not in {str(a).casefold() for a in allowed or ()}]
        return len(latin) >= 2
    if lang not in LATIN:
        return False
    if OTHER_SCRIPTS.search(body):
        return True
    if lang == "en" or not lexicon.available():
        return False
    eng, native = english_words(body, lang, allowed)
    return (len(eng) >= 2 and len(eng) > native) or (len(eng) >= 1 and native == 0 and len(_words(body)) >= 2)


def foreign_hashtag(words: str, lang: str) -> bool:
    """A hashtag (read as words) with ANY English word in a non-English clip, or in the wrong language."""
    if wrong_language(words, lang):
        return True
    return lang in LATIN and lang != "en" and bool(english_words(words, lang)[0])


# 1.2.104: the last-resort titles were clickbait in every language ("WATCH UNTIL THE END!", "WHAT JUST
# HAPPENED?!"). Now calm, first-person lines a streamer would really write (titles.natural checks all of them).
CALM_OTHER: dict[str, list[str]] = {
    "en": ["Clip from today's stream", "This round went my way", "Saved this one from the stream", "One of today's better moments"],
    "tr": ["Yayından bir an", "Bu el benimdi", "Bunu yayından kestim", "Bugünün iyi anlarından"],
    "es": ["Un momento del directo de hoy", "Esta ronda salió bien", "Lo corté del directo", "De lo mejor de hoy"],
    "pt": ["Um momento da live de hoje", "Essa rodada foi minha", "Cortei isso da live", "Um dos melhores de hoje"],
    "de": ["Ein Moment aus dem Stream", "Die Runde lief gut", "Aus dem heutigen Stream", "Einer der besseren Momente heute"],
    "fr": ["Un moment du live d'aujourd'hui", "Cette manche était pour moi", "Coupé du live", "Un des bons moments du jour"],
    "hu": ["Egy pillanat a mai streamből", "Ez a kör jól ment", "Ezt a streamből vágtam ki", "A mai nap egyik jobb pillanata"],
    "pl": ["Moment z dzisiejszego streama", "Ta runda poszła dobrze", "Wycięte ze streama", "Jeden z lepszych momentów dnia"],
    "ru": ["Момент с сегодняшнего стрима", "Этот раунд был мой", "Вырезал со стрима", "Один из лучших моментов дня"],
    "ar": ["لقطة من بث اليوم", "هذه الجولة كانت لي", "قصصتها من البث", "من أفضل لحظات اليوم"],
    "zh": ["今天直播的一段", "这一局打得不错", "从直播里剪的", "今天比较好的一波"],
    "ja": ["今日の配信から", "このラウンドはうまくいった", "配信の切り抜き", "今日のいい場面"],
}
for _lg, _lst in CALM_OTHER.items():
    MOMENT_TITLES.setdefault(_lg, {})["other"] = list(_lst)
