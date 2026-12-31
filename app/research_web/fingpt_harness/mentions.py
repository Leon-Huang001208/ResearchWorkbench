"""Unified `@` Mentions search service for FinGPT V3-M2 (tickers, session files, knowledge, reports)."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from core.observability import get_logger

from ..asset_directory import _pinyin_alias_score, pinyin_abbr
from ..store import StoreError

log = get_logger(__name__)

MAX_MENTION_LIMIT = 20
DEFAULT_MENTION_LIMIT = 8
_KNOWLEDGE_TIMEOUT_SECONDS = 2.5

# Built-in multi-asset benchmark catalog covering major CN/HK/US equities (offline fallback),
# indices, ETFs, public funds, bonds/convertible bonds, global & SGE commodities, and main futures.
_FALLBACK_TICKERS: tuple[dict[str, Any], ...] = (
    # CN A-Share blue chips & popular research names
    {
        "symbol": "600519.SH",
        "code": "600519",
        "name": "贵州茅台",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("茅台", "gzmt", "moutai"),
    },
    {
        "symbol": "300750.SZ",
        "code": "300750",
        "name": "宁德时代",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("宁王", "ndsd", "catl"),
    },
    {
        "symbol": "300308.SZ",
        "code": "300308",
        "name": "中际旭创",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("旭创", "zjxc", "innolight"),
    },
    {
        "symbol": "000858.SZ",
        "code": "000858",
        "name": "五粮液",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("wly",),
    },
    {
        "symbol": "002594.SZ",
        "code": "002594",
        "name": "比亚迪",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("byd",),
    },
    {
        "symbol": "600036.SH",
        "code": "600036",
        "name": "招商银行",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("招行", "zsyh", "cmb"),
    },
    {
        "symbol": "601318.SH",
        "code": "601318",
        "name": "中国平安",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("平安", "zgpa", "pingan"),
    },
    {
        "symbol": "601899.SH",
        "code": "601899",
        "name": "紫金矿业",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("紫金", "zjky"),
    },
    {
        "symbol": "688256.SH",
        "code": "688256",
        "name": "寒武纪-U",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("寒武纪", "hwj", "cambricon"),
    },
    {
        "symbol": "601138.SH",
        "code": "601138",
        "name": "工业富联",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("富联", "gyfl"),
    },
    {
        "symbol": "300502.SZ",
        "code": "300502",
        "name": "新易盛",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("xys",),
    },
    {
        "symbol": "002475.SZ",
        "code": "002475",
        "name": "立讯精密",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("立讯", "lxjm"),
    },
    {
        "symbol": "300760.SZ",
        "code": "300760",
        "name": "迈瑞医疗",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("迈瑞", "mryl"),
    },
    {
        "symbol": "600900.SH",
        "code": "600900",
        "name": "长江电力",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("长电", "cjdl"),
    },
    {
        "symbol": "601088.SH",
        "code": "601088",
        "name": "中国神华",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("神华", "zgsh"),
    },
    {
        "symbol": "601398.SH",
        "code": "601398",
        "name": "工商银行",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("工行", "gsyh", "icbc"),
    },
    {
        "symbol": "300059.SZ",
        "code": "300059",
        "name": "东方财富",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("东财", "dfcf"),
    },
    {
        "symbol": "688981.SH",
        "code": "688981",
        "name": "中芯国际",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("中芯", "zxgj", "smic"),
    },
    {
        "symbol": "000333.SZ",
        "code": "000333",
        "name": "美的集团",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("美的", "mdjt", "midea"),
    },
    {
        "symbol": "600276.SH",
        "code": "600276",
        "name": "恒瑞医药",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("恒瑞", "hryy"),
    },
    # HK equities
    {
        "symbol": "00700.HK",
        "code": "00700",
        "name": "腾讯控股",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("腾讯", "txkg", "tencent", "700"),
    },
    {
        "symbol": "09988.HK",
        "code": "09988",
        "name": "阿里巴巴-W",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("阿里", "阿里巴巴", "albb", "alibaba", "9988"),
    },
    {
        "symbol": "03690.HK",
        "code": "03690",
        "name": "美团-W",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("美团", "mt", "meituan", "3690"),
    },
    {
        "symbol": "01810.HK",
        "code": "01810",
        "name": "小米集团-W",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("小米", "xm", "xmjt", "xiaomi", "1810"),
    },
    {
        "symbol": "01211.HK",
        "code": "01211",
        "name": "比亚迪股份",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("比亚迪港股", "bydgf", "byd", "1211"),
    },
    {
        "symbol": "00981.HK",
        "code": "00981",
        "name": "中芯国际",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("中芯港股", "zxgj", "smic", "981"),
    },
    {
        "symbol": "00883.HK",
        "code": "00883",
        "name": "中国海洋石油",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("中海油", "zhy", "zghysy", "cnooc", "883"),
    },
    # US equities
    {
        "symbol": "AAPL.US",
        "code": "AAPL",
        "name": "苹果",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("apple", "aapl", "pg", "苹果公司"),
    },
    {
        "symbol": "NVDA.US",
        "code": "NVDA",
        "name": "英伟达",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("nvidia", "nvda", "ywd"),
    },
    {
        "symbol": "MSFT.US",
        "code": "MSFT",
        "name": "微软",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("microsoft", "msft", "wr"),
    },
    {
        "symbol": "GOOGL.US",
        "code": "GOOGL",
        "name": "谷歌",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("google", "alphabet", "googl", "goog", "gg"),
    },
    {
        "symbol": "AMZN.US",
        "code": "AMZN",
        "name": "亚马逊",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("amazon", "amzn", "ymx"),
    },
    {
        "symbol": "TSLA.US",
        "code": "TSLA",
        "name": "特斯拉",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("tesla", "tsla", "tsl"),
    },
    {
        "symbol": "META.US",
        "code": "META",
        "name": "Meta",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("meta", "facebook"),
    },
    {
        "symbol": "TSM.US",
        "code": "TSM",
        "name": "台积电",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("tsmc", "tsm", "tjd"),
    },
    {
        "symbol": "AVGO.US",
        "code": "AVGO",
        "name": "博通",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("broadcom", "avgo", "bt"),
    },
    {
        "symbol": "PDD.US",
        "code": "PDD",
        "name": "拼多多",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("pdd", "pinduoduo"),
    },
    # Major ETFs (official names with fund manager + short aliases)
    {
        "symbol": "510300.SH",
        "code": "510300",
        "name": "沪深300ETF华泰柏瑞",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("沪深300ETF", "300etf", "hs300etf", "华泰柏瑞沪深300"),
    },
    {
        "symbol": "510500.SH",
        "code": "510500",
        "name": "中证500ETF南方",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("中证500ETF", "500etf", "zz500etf", "南方中证500"),
    },
    {
        "symbol": "510050.SH",
        "code": "510050",
        "name": "上证50ETF华夏",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("上证50ETF", "50etf", "sz50etf", "华夏上证50"),
    },
    {
        "symbol": "159915.SZ",
        "code": "159915",
        "name": "创业板ETF易方达",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("创业板ETF", "cybetf", "易方达创业板"),
    },
    {
        "symbol": "588000.SH",
        "code": "588000",
        "name": "科创50ETF华夏",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("科创50ETF", "kc50etf", "华夏科创50"),
    },
    {
        "symbol": "512100.SH",
        "code": "512100",
        "name": "中证1000ETF南方",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("中证1000ETF", "1000etf", "zz1000etf"),
    },
    {
        "symbol": "513180.SH",
        "code": "513180",
        "name": "恒生科技ETF华夏",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("恒生科技ETF", "hskjetf", "hketf", "恒科etf"),
    },
    {
        "symbol": "513100.SH",
        "code": "513100",
        "name": "纳指ETF国泰",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("纳指ETF", "nzetf", "nsdketf", "纳斯达克etf", "国泰纳斯达克100"),
    },
    {
        "symbol": "513500.SH",
        "code": "513500",
        "name": "标普500ETF博时",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("标普500ETF", "bp500etf", "bpetf", "spxetf"),
    },
    {
        "symbol": "513050.SH",
        "code": "513050",
        "name": "中概互联网ETF易方达",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("中概互联ETF", "zghletf", "zgetf", "中概互联网"),
    },
    {
        "symbol": "518880.SH",
        "code": "518880",
        "name": "黄金ETF华安",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("黄金ETF", "hjetf", "goldetf", "华安黄金"),
    },
    {
        "symbol": "512880.SH",
        "code": "512880",
        "name": "证券ETF国泰",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("证券ETF", "zqetf", "qsetf", "券商etf"),
    },
    {
        "symbol": "512480.SH",
        "code": "512480",
        "name": "半导体ETF国联安",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("半导体ETF", "bdtetf", "xpetf", "芯片etf"),
    },
    {
        "symbol": "512010.SH",
        "code": "512010",
        "name": "医药ETF易方达",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("医药ETF", "yyetf", "易方达沪深300医药"),
    },
    {
        "symbol": "510880.SH",
        "code": "510880",
        "name": "红利ETF华泰柏瑞",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("红利ETF", "hletf"),
    },
    {
        "symbol": "512890.SH",
        "code": "512890",
        "name": "红利低波ETF华泰柏瑞",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("红利低波ETF", "hldbetf", "红利低波"),
    },
    {
        "symbol": "511090.SH",
        "code": "511090",
        "name": "30年国债ETF鹏扬",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("30年国债ETF", "gzetf", "30ngzetf", "国债etf", "债券etf"),
    },
    {
        "symbol": "511260.SH",
        "code": "511260",
        "name": "十年国债ETF国泰",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("十年国债ETF", "sngzetf", "10ngzetf", "国债etf"),
    },
    {
        "symbol": "511380.SH",
        "code": "511380",
        "name": "可转债ETF博时",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("可转债ETF", "kzzetf", "zzetf"),
    },
    {
        "symbol": "159981.SZ",
        "code": "159981",
        "name": "能源化工ETF建信",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("能源化工ETF", "nyhgetf", "商品etf"),
    },
    # Popular public funds
    {
        "symbol": "110011.OF",
        "code": "110011",
        "name": "易方达优质精选混合",
        "market": "OF",
        "asset_type": "fund",
        "aliases": ("yfdyzjx", "yfdzxp", "易方达中小盘", "基金"),
    },
    {
        "symbol": "005827.OF",
        "code": "005827",
        "name": "易方达蓝筹精选混合",
        "market": "OF",
        "asset_type": "fund",
        "aliases": ("yfdlcjx", "lcjx", "蓝筹精选", "基金"),
    },
    {
        "symbol": "161725.OF",
        "code": "161725",
        "name": "招商中证白酒指数",
        "market": "OF",
        "asset_type": "fund",
        "aliases": ("zsbj", "bjjj", "白酒基金", "基金"),
    },
    {
        "symbol": "000001.OF",
        "code": "000001",
        "name": "华夏成长混合",
        "market": "OF",
        "asset_type": "fund",
        "aliases": ("hxcz", "华夏成长", "基金"),
    },
    {
        "symbol": "110022.OF",
        "code": "110022",
        "name": "易方达消费行业股票",
        "market": "OF",
        "asset_type": "fund",
        "aliases": ("yfdxf", "xfhy", "消费基金", "基金"),
    },
    {
        "symbol": "163406.OF",
        "code": "163406",
        "name": "兴全合润混合",
        "market": "OF",
        "asset_type": "fund",
        "aliases": ("xqhr", "兴全合润", "基金"),
    },
    # Major Indices
    {
        "symbol": "000001.SH",
        "code": "000001",
        "name": "上证指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("大盘", "上证", "上证综指", "szzs", "sz", "sh000001", "shcomp"),
    },
    {
        "symbol": "399001.SZ",
        "code": "399001",
        "name": "深证成指",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("深成指", "szcz", "scz", "sz399001"),
    },
    {
        "symbol": "000300.SH",
        "code": "000300",
        "name": "沪深300",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("hs300", "csi300", "沪深300指数"),
    },
    {
        "symbol": "000688.SH",
        "code": "000688",
        "name": "科创50",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("kc50", "star50", "科创板50"),
    },
    {
        "symbol": "000905.SH",
        "code": "000905",
        "name": "中证500",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("zz500", "csi500"),
    },
    {
        "symbol": "000852.SH",
        "code": "000852",
        "name": "中证1000",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("zz1000", "csi1000"),
    },
    {
        "symbol": "000016.SH",
        "code": "000016",
        "name": "上证50",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("sz50", "sse50"),
    },
    {
        "symbol": "399006.SZ",
        "code": "399006",
        "name": "创业板指",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("cybz", "cyb", "chinext", "创业板"),
    },
    {
        "symbol": "899050.BJ",
        "code": "899050",
        "name": "北证50",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("bz50", "bj899050"),
    },
    # Core CSI official total-return & broad indices (synced to local WorkDisk lake)
    {
        "symbol": "H00922.CSI",
        "code": "H00922",
        "name": "中证红利全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00922", "zzhlqsy", "红利全收益", "中证红利全收益", "中证红利"),
    },
    {
        "symbol": "000922.CSI",
        "code": "000922",
        "name": "中证红利指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("000922", "zzhl", "csidividend", "中证红利"),
    },
    {
        "symbol": "H00300.CSI",
        "code": "H00300",
        "name": "沪深300全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00300", "hs300qsy", "沪深300全收益"),
    },
    {
        "symbol": "H00905.CSI",
        "code": "H00905",
        "name": "中证小盘500全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00905", "zz500qsy", "中证500全收益"),
    },
    {
        "symbol": "H00852.CSI",
        "code": "H00852",
        "name": "中证1000全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00852", "zz1000qsy", "中证1000全收益"),
    },
    {
        "symbol": "H00016.CSI",
        "code": "H00016",
        "name": "上证50全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00016", "sz50qsy", "上证50全收益"),
    },
    {
        "symbol": "H30269.CSI",
        "code": "H30269",
        "name": "中证红利低波动指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h30269", "hldb", "红利低波", "红利低波全收益"),
    },
    {
        "symbol": "000510.CSI",
        "code": "000510",
        "name": "中证A500指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("000510", "zza500", "a500", "中证a500"),
    },
    {
        "symbol": "932000.CSI",
        "code": "932000",
        "name": "中证2000指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("932000", "zz2000", "csi2000", "中证2000"),
    },
    # Extended verified core CSI H-prefix total-return & flagship indices
    {
        "symbol": "H00985.CSI",
        "code": "H00985",
        "name": "中证全指全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00985", "zzqzqsy", "中证全指全收益"),
    },
    {
        "symbol": "H00906.CSI",
        "code": "H00906",
        "name": "中证800全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00906", "zz800qsy", "中证800全收益"),
    },
    {
        "symbol": "H00903.CSI",
        "code": "H00903",
        "name": "中证A100全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00903", "zza100qsy", "中证a100全收益"),
    },
    {
        "symbol": "H00015.CSI",
        "code": "H00015",
        "name": "上证红利全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00015", "szhlqsy", "上证红利全收益"),
    },
    {
        "symbol": "H00932.CSI",
        "code": "H00932",
        "name": "中证主要消费全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00932", "zyxfqsy", "主要消费全收益"),
    },
    {
        "symbol": "H00933.CSI",
        "code": "H00933",
        "name": "中证医药卫生全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00933", "yywsqsy", "医药卫生全收益"),
    },
    {
        "symbol": "H00986.CSI",
        "code": "H00986",
        "name": "中证全指能源全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00986", "qznyqsy", "全指能源全收益"),
    },
    {
        "symbol": "H00987.CSI",
        "code": "H00987",
        "name": "中证全指原材料全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00987", "qzyclqsy", "全指材料全收益"),
    },
    {
        "symbol": "H00988.CSI",
        "code": "H00988",
        "name": "中证全指工业全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00988", "qzgyqsy", "全指工业全收益"),
    },
    {
        "symbol": "H00989.CSI",
        "code": "H00989",
        "name": "中证全指可选消费全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00989", "qzkxqsy", "全指可选消费全收益"),
    },
    {
        "symbol": "H00990.CSI",
        "code": "H00990",
        "name": "中证全指主要消费全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00990", "qzxfqsy", "全指消费全收益"),
    },
    {
        "symbol": "H00991.CSI",
        "code": "H00991",
        "name": "中证全指医药卫生全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00991", "qzyyqsy", "全指医药全收益"),
    },
    {
        "symbol": "H00992.CSI",
        "code": "H00992",
        "name": "中证全指金融地产全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00992", "qzjrdcqsy", "金融地产全收益"),
    },
    {
        "symbol": "H00993.CSI",
        "code": "H00993",
        "name": "中证全指信息技术全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00993", "qzxxjsqsy", "全指信息全收益"),
    },
    {
        "symbol": "H00994.CSI",
        "code": "H00994",
        "name": "中证全指通信服务全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00994", "qztxqsy", "全指通信全收益"),
    },
    {
        "symbol": "H00995.CSI",
        "code": "H00995",
        "name": "中证全指公用事业全收益指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h00995", "qzgysyqsy", "全指公用全收益"),
    },
    {
        "symbol": "H30184.CSI",
        "code": "H30184",
        "name": "中证全指半导体产品与设备指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h30184", "bdt", "中华半导体", "中证半导体"),
    },
    {
        "symbol": "H30533.CSI",
        "code": "H30533",
        "name": "中证海外中国互联网50指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h30533", "zghl50", "中国互联网50", "中概互联50"),
    },
    {
        "symbol": "H30094.CSI",
        "code": "H30094",
        "name": "中证主要消费红利指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h30094", "xfhl", "消费红利"),
    },
    {
        "symbol": "H11136.CSI",
        "code": "H11136",
        "name": "中证海外中国互联网指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("h11136", "zghl", "中国互联网"),
    },
    # Global major market indices beyond US/HK core
    {
        "symbol": "HXC",
        "code": "HXC",
        "name": "纳斯达克中国金龙指数",
        "market": "US",
        "asset_type": "index",
        "aliases": ("hxc", "zgjl", "金龙指数", "中概金龙"),
    },
    {
        "symbol": "N225.GI",
        "code": "N225",
        "name": "日经225指数",
        "market": "JP",
        "asset_type": "index",
        "aliases": ("n225", "nky", "rj225", "日经225", "日经"),
    },
    {
        "symbol": "GDAXI.GI",
        "code": "GDAXI",
        "name": "德国DAX30指数",
        "market": "DE",
        "asset_type": "index",
        "aliases": ("gdaxi", "dax", "dgdax", "德国dax"),
    },
    {
        "symbol": "FTSE.GI",
        "code": "FTSE",
        "name": "英国富时100指数",
        "market": "UK",
        "asset_type": "index",
        "aliases": ("ftse", "ukx", "fs100", "富时100"),
    },
    {
        "symbol": "FCHI.GI",
        "code": "FCHI",
        "name": "法国CAC40指数",
        "market": "FR",
        "asset_type": "index",
        "aliases": ("fchi", "cac40", "cac", "法国cac40"),
    },
    {
        "symbol": "KS11.GI",
        "code": "KS11",
        "name": "韩国KOSPI综合指数",
        "market": "KR",
        "asset_type": "index",
        "aliases": ("ks11", "kospi", "hg", "韩国综合"),
    },
    {
        "symbol": "BSESN.GI",
        "code": "BSESN",
        "name": "印度孟买SENSEX指数",
        "market": "IN",
        "asset_type": "index",
        "aliases": ("bsesn", "sensex", "yd", "印度sensex"),
    },
    {
        "symbol": "TWII.GI",
        "code": "TWII",
        "name": "台湾加权指数",
        "market": "TW",
        "asset_type": "index",
        "aliases": ("twii", "twse", "tw", "台湾加权"),
    },
    {
        "symbol": "FTSE_A50",
        "code": "FTSE_A50",
        "name": "富时中国A50指数",
        "market": "SG",
        "asset_type": "index",
        "aliases": ("a50", "fsa50", "ftsea50", "富时a50"),
    },
    {
        "symbol": "DXY",
        "code": "DXY",
        "name": "美元指数",
        "market": "US",
        "asset_type": "index",
        "aliases": ("dxy", "myzs", "美元指数", "usdindex"),
    },
    # 31 Shenwan SW1 industry indices (synced to local WorkDisk lake)
    {
        "symbol": "801010.SI",
        "code": "801010",
        "name": "农林牧渔",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("nlmy", "sw1", "申万农林牧渔", "农业"),
    },
    {
        "symbol": "801030.SI",
        "code": "801030",
        "name": "基础化工",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("jchg", "sw1", "申万基础化工", "化工"),
    },
    {
        "symbol": "801040.SI",
        "code": "801040",
        "name": "钢铁",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("gt", "sw1", "申万钢铁"),
    },
    {
        "symbol": "801050.SI",
        "code": "801050",
        "name": "有色金属",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("ysjs", "sw1", "申万有色金属", "有色"),
    },
    {
        "symbol": "801080.SI",
        "code": "801080",
        "name": "电子",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("dz", "sw1", "申万电子"),
    },
    {
        "symbol": "801110.SI",
        "code": "801110",
        "name": "家用电器",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("jydq", "sw1", "申万家用电器", "家电"),
    },
    {
        "symbol": "801120.SI",
        "code": "801120",
        "name": "食品饮料",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("spyl", "sw1", "申万食品饮料", "消费"),
    },
    {
        "symbol": "801130.SI",
        "code": "801130",
        "name": "纺织服饰",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("fzfs", "sw1", "申万纺织服饰"),
    },
    {
        "symbol": "801140.SI",
        "code": "801140",
        "name": "轻工制造",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("qgzz", "sw1", "申万轻工制造"),
    },
    {
        "symbol": "801150.SI",
        "code": "801150",
        "name": "医药生物",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("yysw", "sw1", "申万医药生物", "医药"),
    },
    {
        "symbol": "801160.SI",
        "code": "801160",
        "name": "公用事业",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("gysy", "sw1", "申万公用事业"),
    },
    {
        "symbol": "801170.SI",
        "code": "801170",
        "name": "交通运输",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("jtys", "sw1", "申万交通运输", "交运"),
    },
    {
        "symbol": "801180.SI",
        "code": "801180",
        "name": "房地产",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("fdc", "sw1", "申万房地产", "地产"),
    },
    {
        "symbol": "801200.SI",
        "code": "801200",
        "name": "商贸零售",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("smls", "sw1", "申万商贸零售"),
    },
    {
        "symbol": "801210.SI",
        "code": "801210",
        "name": "社会服务",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("shfw", "sw1", "申万社会服务"),
    },
    {
        "symbol": "801230.SI",
        "code": "801230",
        "name": "综合",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("zh", "sw1", "申万综合"),
    },
    {
        "symbol": "801710.SI",
        "code": "801710",
        "name": "建筑材料",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("jzcl", "sw1", "申万建筑材料", "建材"),
    },
    {
        "symbol": "801720.SI",
        "code": "801720",
        "name": "建筑装饰",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("jzzs", "sw1", "申万建筑装饰"),
    },
    {
        "symbol": "801730.SI",
        "code": "801730",
        "name": "电力设备",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("dlsb", "sw1", "申万电力设备", "电新"),
    },
    {
        "symbol": "801740.SI",
        "code": "801740",
        "name": "国防军工",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("gfjg", "sw1", "申万国防军工", "军工"),
    },
    {
        "symbol": "801750.SI",
        "code": "801750",
        "name": "计算机",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("jsj", "sw1", "申万计算机"),
    },
    {
        "symbol": "801760.SI",
        "code": "801760",
        "name": "传媒",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("cm", "sw1", "申万传媒"),
    },
    {
        "symbol": "801770.SI",
        "code": "801770",
        "name": "通信",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("tx", "sw1", "申万通信"),
    },
    {
        "symbol": "801780.SI",
        "code": "801780",
        "name": "银行",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("yh", "sw1", "申万银行"),
    },
    {
        "symbol": "801790.SI",
        "code": "801790",
        "name": "非银金融",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("fyjr", "sw1", "申万非银金融", "非银", "券商"),
    },
    {
        "symbol": "801880.SI",
        "code": "801880",
        "name": "汽车",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("qc", "sw1", "申万汽车"),
    },
    {
        "symbol": "801890.SI",
        "code": "801890",
        "name": "机械设备",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("jxsb", "sw1", "申万机械设备", "机械"),
    },
    {
        "symbol": "801950.SI",
        "code": "801950",
        "name": "煤炭",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("mt", "sw1", "申万煤炭"),
    },
    {
        "symbol": "801960.SI",
        "code": "801960",
        "name": "石油石化",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("sysh", "sw1", "申万石油石化"),
    },
    {
        "symbol": "801970.SI",
        "code": "801970",
        "name": "环保",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("hb", "sw1", "申万环保"),
    },
    {
        "symbol": "801980.SI",
        "code": "801980",
        "name": "美容护理",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("mrhl", "sw1", "申万美容护理", "美护"),
    },
    {
        "symbol": "HSI.HI",
        "code": "HSI",
        "name": "恒生指数",
        "market": "HK",
        "asset_type": "index",
        "aliases": ("恒指", "hz", "hszs", "hangseng"),
    },
    {
        "symbol": "HSTECH.HI",
        "code": "HSTECH",
        "name": "恒生科技指数",
        "market": "HK",
        "asset_type": "index",
        "aliases": ("恒科", "hk", "hskj"),
    },
    {
        "symbol": "HSCEI.HI",
        "code": "HSCEI",
        "name": "恒生国企指数",
        "market": "HK",
        "asset_type": "index",
        "aliases": ("国企指数", "gq", "hsgq"),
    },
    {
        "symbol": "DJI.GI",
        "code": "DJI",
        "name": "道琼斯工业平均指数",
        "market": "US",
        "asset_type": "index",
        "aliases": ("道指", "dqs", "dz", "dow", "djia"),
    },
    {
        "symbol": "SP500.GI",
        "code": "SP500",
        "name": "标普500",
        "market": "US",
        "asset_type": "index",
        "aliases": ("spx", "bp", "bp500", "sp500", "标普"),
    },
    {
        "symbol": "NASDAQ.GI",
        "code": "NASDAQ",
        "name": "纳斯达克综合指数",
        "market": "US",
        "asset_type": "index",
        "aliases": ("纳指", "nz", "nsdk", "ixic", "nasdaq"),
    },
    {
        "symbol": "NDX.GI",
        "code": "NDX",
        "name": "纳斯达克100指数",
        "market": "US",
        "asset_type": "index",
        "aliases": ("纳指100", "nz100", "nsdk100", "nasdaq100"),
    },
    # Representative convertible bonds & sovereign bond benchmarks
    {
        "symbol": "113052.SH",
        "code": "113052",
        "name": "兴业转债",
        "market": "CN",
        "asset_type": "bond",
        "aliases": ("xyzz", "kzz", "可转债", "债券"),
    },
    {
        "symbol": "113042.SH",
        "code": "113042",
        "name": "上银转债",
        "market": "CN",
        "asset_type": "bond",
        "aliases": ("syzz", "kzz", "可转债", "债券"),
    },
    {
        "symbol": "127045.SZ",
        "code": "127045",
        "name": "牧原转债",
        "market": "CN",
        "asset_type": "bond",
        "aliases": ("myzz", "kzz", "可转债", "债券"),
    },
    {
        "symbol": "118034.SH",
        "code": "118034",
        "name": "晶科转债",
        "market": "CN",
        "asset_type": "bond",
        "aliases": ("jkzz", "kzz", "可转债", "债券"),
    },
    {
        "symbol": "110059.SH",
        "code": "110059",
        "name": "浦发转债",
        "market": "CN",
        "asset_type": "bond",
        "aliases": ("pfzz", "kzz", "可转债", "债券"),
    },
    {
        "symbol": "113050.SH",
        "code": "113050",
        "name": "南银转债",
        "market": "CN",
        "asset_type": "bond",
        "aliases": ("nyzz", "kzz", "可转债", "债券"),
    },
    # Global spot precious metals & commodities
    {
        "symbol": "XAUUSD",
        "code": "XAUUSD",
        "name": "伦敦金现 (XAU/USD)",
        "market": "LBMA",
        "asset_type": "commodity",
        "aliases": (
            "xau",
            "gold",
            "spotgold",
            "ldj",
            "ldjx",
            "hj",
            "伦敦金",
            "现货黄金",
            "黄金",
            "商品",
        ),
    },
    {
        "symbol": "XAGUSD",
        "code": "XAGUSD",
        "name": "伦敦银现 (XAG/USD)",
        "market": "LBMA",
        "asset_type": "commodity",
        "aliases": (
            "xag",
            "silver",
            "spotsilver",
            "ldy",
            "ldyx",
            "by",
            "伦敦银",
            "现货白银",
            "白银",
            "商品",
        ),
    },
    {
        "symbol": "WTI",
        "code": "WTI",
        "name": "WTI 纽约原油",
        "market": "NYMEX",
        "asset_type": "commodity",
        "aliases": (
            "cl",
            "usoil",
            "crude",
            "nyyy",
            "myy",
            "yy",
            "纽约原油",
            "美原油",
            "原油",
            "商品",
        ),
    },
    {
        "symbol": "BRENT",
        "code": "BRENT",
        "name": "布伦特原油",
        "market": "ICE",
        "asset_type": "commodity",
        "aliases": ("oil", "ukoil", "blt", "bltyy", "yy", "布伦特", "原油", "商品"),
    },
    {
        "symbol": "LMECU",
        "code": "LMECU",
        "name": "LME 伦铜",
        "market": "LME",
        "asset_type": "commodity",
        "aliases": ("cad", "copper", "lt", "伦铜", "国际铜", "铜", "商品"),
    },
    {
        "symbol": "COMEXGC",
        "code": "COMEXGC",
        "name": "COMEX 黄金",
        "market": "COMEX",
        "asset_type": "commodity",
        "aliases": ("gc", "nyhj", "纽约黄金", "comex金"),
    },
    {
        "symbol": "COMEXSI",
        "code": "COMEXSI",
        "name": "COMEX 白银",
        "market": "COMEX",
        "asset_type": "commodity",
        "aliases": ("si", "nyby", "纽约白银", "comex银"),
    },
    {
        "symbol": "COMEXHG",
        "code": "COMEXHG",
        "name": "COMEX 美铜",
        "market": "COMEX",
        "asset_type": "commodity",
        "aliases": ("hg", "mt", "美铜", "comex铜"),
    },
    # SGE domestic precious-metal spots
    {
        "symbol": "AU9999",
        "code": "AU9999",
        "name": "黄金现货 AU9999",
        "market": "SGE",
        "asset_type": "commodity",
        "aliases": ("hjxh", "sgeau9999", "上金所黄金", "黄金"),
    },
    {
        "symbol": "AUTD",
        "code": "AUTD",
        "name": "黄金延期 Au(T+D)",
        "market": "SGE",
        "asset_type": "commodity",
        "aliases": ("hjyq", "au(t+d)", "黄金td", "黄金延期"),
    },
    {
        "symbol": "SHAU",
        "code": "SHAU",
        "name": "上海金 SHAU",
        "market": "SGE",
        "asset_type": "commodity",
        "aliases": ("shj", "sgeshau", "上海金", "基准金价"),
    },
    {
        "symbol": "PT9995",
        "code": "PT9995",
        "name": "铂金现货 PT9995",
        "market": "SGE",
        "asset_type": "commodity",
        "aliases": ("bjxh", "bj", "sgept9995", "铂金"),
    },
    {
        "symbol": "IAU9999",
        "code": "IAU9999",
        "name": "国际板黄金 iAu9999",
        "market": "SGE",
        "asset_type": "commodity",
        "aliases": ("gjbhj", "sgeiau9999", "国际板黄金"),
    },
    # Domestic continuous main futures (commodities, equity indices, treasury bonds)
    {
        "symbol": "AU0",
        "code": "AU0",
        "name": "沪金主连 AU0",
        "market": "SHFE",
        "asset_type": "futures",
        "aliases": ("hj", "hjzl", "shfau", "黄金期货", "沪金"),
    },
    {
        "symbol": "AG0",
        "code": "AG0",
        "name": "沪银主连 AG0",
        "market": "SHFE",
        "asset_type": "futures",
        "aliases": ("hy", "hyzl", "shfag", "白银期货", "沪银"),
    },
    {
        "symbol": "CU0",
        "code": "CU0",
        "name": "沪铜主连 CU0",
        "market": "SHFE",
        "asset_type": "futures",
        "aliases": ("ht", "htzl", "shfcu", "铜期货", "沪铜"),
    },
    {
        "symbol": "SC0",
        "code": "SC0",
        "name": "原油主连 SC0",
        "market": "INE",
        "asset_type": "futures",
        "aliases": ("yy", "yyzl", "yyqh", "inesc", "上海原油", "原油期货"),
    },
    {
        "symbol": "RB0",
        "code": "RB0",
        "name": "螺纹钢主连 RB0",
        "market": "SHFE",
        "asset_type": "futures",
        "aliases": ("lwg", "lw", "shfrb", "螺纹钢"),
    },
    {
        "symbol": "I0",
        "code": "I0",
        "name": "铁矿石主连 I0",
        "market": "DCE",
        "asset_type": "futures",
        "aliases": ("tks", "tk", "dcei", "铁矿石"),
    },
    {
        "symbol": "M0",
        "code": "M0",
        "name": "豆粕主连 M0",
        "market": "DCE",
        "asset_type": "futures",
        "aliases": ("dp", "dcem", "豆粕"),
    },
    {
        "symbol": "LC0",
        "code": "LC0",
        "name": "碳酸锂主连 LC0",
        "market": "GFEX",
        "asset_type": "futures",
        "aliases": ("tsl", "gfelc", "碳酸锂"),
    },
    {
        "symbol": "IF0",
        "code": "IF0",
        "name": "沪深300期指主连 IF0",
        "market": "CFFEX",
        "asset_type": "futures",
        "aliases": ("gzqh", "hs300qh", "cfeif", "股指期货", "沪深300期货"),
    },
    {
        "symbol": "IH0",
        "code": "IH0",
        "name": "上证50期指主连 IH0",
        "market": "CFFEX",
        "asset_type": "futures",
        "aliases": ("sz50qh", "cfeih", "上证50期货"),
    },
    {
        "symbol": "IC0",
        "code": "IC0",
        "name": "中证500期指主连 IC0",
        "market": "CFFEX",
        "asset_type": "futures",
        "aliases": ("zz500qh", "cfeic", "中证500期货"),
    },
    {
        "symbol": "IM0",
        "code": "IM0",
        "name": "中证1000期指主连 IM0",
        "market": "CFFEX",
        "asset_type": "futures",
        "aliases": ("zz1000qh", "cfeim", "中证1000期货"),
    },
    {
        "symbol": "TL0",
        "code": "TL0",
        "name": "30年期国债主连 TL0",
        "market": "CFFEX",
        "asset_type": "futures",
        "aliases": ("gzqh", "30ngzqh", "cfetl", "国债期货", "30年国债期货", "债券"),
    },
    {
        "symbol": "T0",
        "code": "T0",
        "name": "10年期国债主连 T0",
        "market": "CFFEX",
        "asset_type": "futures",
        "aliases": ("gzqh", "10ngzqh", "cfet", "国债期货", "10年国债期货", "债券"),
    },
    {
        "symbol": "TF0",
        "code": "TF0",
        "name": "5年期国债主连 TF0",
        "market": "CFFEX",
        "asset_type": "futures",
        "aliases": ("5ngzqh", "cfetf", "5年国债期货", "国债期货"),
    },
    {
        "symbol": "TS0",
        "code": "TS0",
        "name": "2年期国债主连 TS0",
        "market": "CFFEX",
        "asset_type": "futures",
        "aliases": ("2ngzqh", "cfets", "2年国债期货", "国债期货"),
    },
)

_SIX_DIGIT_RE = re.compile(r"^\d{6}$")


def _clamp_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int):
        return DEFAULT_MENTION_LIMIT
    return max(1, min(MAX_MENTION_LIMIT, limit))


def _format_ticker_item(
    *,
    symbol: str,
    code: str,
    name: str,
    market: str,
    asset_type: str,
) -> dict[str, Any]:
    clean_symbol = str(symbol or "").strip()
    clean_code = str(code or clean_symbol.split(".")[0]).strip()
    clean_name = str(name or clean_symbol).strip()
    clean_market = str(market or "CN").strip().upper()
    clean_type = str(asset_type or "stock").strip().lower()
    return {
        "kind": "ticker",
        "id": clean_symbol,
        "symbol": clean_symbol,
        "code": clean_code,
        "name": clean_name,
        "market": clean_market,
        "asset_type": clean_type,
        "subtitle": f"{clean_symbol} · {clean_market}",
    }


def _score_ticker_row(row: dict[str, Any], q_low: str) -> int:
    if not q_low:
        return 10
    sym_low = str(row.get("symbol") or "").lower()
    code_low = str(row.get("code") or sym_low.split(".")[0]).lower()
    name_low = str(row.get("name") or "").lower()
    py = str(row.get("pinyin_abbr") or pinyin_abbr(str(row.get("name") or ""))).lower()
    aliases = [str(a).lower() for a in row.get("aliases") or () if str(a).strip()]

    if q_low in {sym_low, code_low, name_low} or q_low in aliases:
        return 1000
    if py and py == q_low:
        return 950
    if sym_low.startswith(q_low) or code_low.startswith(q_low):
        return 800
    if name_low.startswith(q_low):
        return 750
    if py and py.startswith(q_low):
        return 700
    if any(a.startswith(q_low) for a in aliases):
        return 650
    if q_low in name_low:
        return 500
    if q_low in sym_low or q_low in code_low:
        return 450
    if any(q_low in a for a in aliases):
        return 400
    if py and q_low in py:
        return 350
    alias_score = _pinyin_alias_score(str(row.get("name") or ""), q_low)
    if alias_score >= 270:
        return 940
    if alias_score >= 170:
        return 690
    if alias_score >= 0:
        return 340
    return 0


def _synthesize_six_digit_multi_assets(q_low: str) -> list[tuple[int, dict[str, Any]]]:
    """Synthesize direct 6-digit ETF, index, bond, CSI/CNI/Huazheng/SW index, or public fund candidates when not in catalog."""
    q_up = q_low.upper()
    csi_tr_match = re.fullmatch(r"([HNL]\d{5})(?:\.CSI)?", q_up)
    if csi_tr_match:
        code = csi_tr_match.group(1)
        return [
            (
                870,
                {
                    "symbol": f"{code}.CSI",
                    "code": code,
                    "name": f"中证指数 {code}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        ]
    if re.fullmatch(r"(?:000\d{3}|93\d{4}|95\d{4})\.CSI", q_up):
        code = q_up.split(".", 1)[0]
        return [
            (
                870,
                {
                    "symbol": q_up,
                    "code": code,
                    "name": f"中证指数 {code}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        ]
    cni_match = re.fullmatch(r"((?:98|48|97|47|92)\d{4}|CN\d{4})(?:\.CNI)?", q_up)
    if cni_match:
        code = cni_match.group(1)
        return [
            (
                870,
                {
                    "symbol": f"{code}.CNI",
                    "code": code,
                    "name": f"国证指数 {code}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        ]
    hz_match = re.fullmatch(r"(99\d{4}|T\d{5})(?:\.SSI)?", q_up)
    if hz_match:
        code = hz_match.group(1)
        return [
            (
                870,
                {
                    "symbol": f"{code}.SSI",
                    "code": code,
                    "name": f"华证指数 {code}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        ]
    if re.fullmatch(r"801\d{3}\.SI", q_up):
        code = q_up.split(".", 1)[0]
        return [
            (
                870,
                {
                    "symbol": q_up,
                    "code": code,
                    "name": f"申万行业指数 {code}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        ]
    if not _SIX_DIGIT_RE.match(q_low):
        return []
    out: list[tuple[int, dict[str, Any]]] = []
    if re.match(r"^(51|56|58)\d{4}$", q_low):
        out.append(
            (
                860,
                {
                    "symbol": f"{q_low}.SH",
                    "code": q_low,
                    "name": f"上交所 ETF {q_low}",
                    "market": "CN",
                    "asset_type": "etf",
                },
            )
        )
    elif re.match(r"^159\d{3}$", q_low):
        out.append(
            (
                860,
                {
                    "symbol": f"{q_low}.SZ",
                    "code": q_low,
                    "name": f"深交所 ETF {q_low}",
                    "market": "CN",
                    "asset_type": "etf",
                },
            )
        )
    elif re.match(r"^399\d{3}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.SZ",
                    "code": q_low,
                    "name": f"深证指数 {q_low}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        )
    elif re.match(r"^899\d{3}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.BJ",
                    "code": q_low,
                    "name": f"北证指数 {q_low}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        )
    elif re.match(r"^9[35]\d{4}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.CSI",
                    "code": q_low,
                    "name": f"中证指数 {q_low}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        )
    elif re.match(r"^801\d{3}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.SI",
                    "code": q_low,
                    "name": f"申万行业指数 {q_low}",
                    "market": "CN",
                    "asset_type": "index",
                },
            )
        )
    elif re.match(r"^(110|113|118)\d{3}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.SH",
                    "code": q_low,
                    "name": f"上交所债券 {q_low}",
                    "market": "CN",
                    "asset_type": "bond",
                },
            )
        )
    elif re.match(r"^(123|127|128)\d{3}$", q_low):
        out.append(
            (
                850,
                {
                    "symbol": f"{q_low}.SZ",
                    "code": q_low,
                    "name": f"深交所债券 {q_low}",
                    "market": "CN",
                    "asset_type": "bond",
                },
            )
        )
    if re.match(r"^(0[0-9]|1[016]|2[0-9]|3[0-9]|4[0-9]|5[0168])\d{4}$", q_low):
        out.append(
            (
                620,
                {
                    "symbol": f"{q_low}.OF",
                    "code": q_low,
                    "name": f"公募基金 {q_low}",
                    "market": "OF",
                    "asset_type": "fund",
                },
            )
        )
    return out


def _resolve_asset_directory(research_service: Any) -> Any:
    if research_service is None:
        return None
    asset_workspace = getattr(research_service, "asset_workspace", None)
    directory = getattr(asset_workspace, "directory", None) if asset_workspace is not None else None
    if directory is not None and callable(getattr(directory, "search", None)):
        return directory
    assets = getattr(research_service, "assets", None)
    directory = getattr(assets, "directory", None) if assets is not None else None
    if directory is not None and callable(getattr(directory, "search", None)):
        return directory
    return None


def _resolve_local_reader(research_service: Any) -> Any:
    if research_service is None:
        return None
    for candidate in (
        getattr(research_service, "local_reader", None),
        getattr(getattr(research_service, "datahub", None), "local_reader", None),
    ):
        if candidate is not None and callable(
            getattr(candidate, "search_lake_assets_cached", None)
        ):
            return candidate
    return None


def _normalize_lake_market_and_type(exchange: str, asset_type: str) -> tuple[str, str]:
    exch = str(exchange or "").strip().upper()
    atype = str(asset_type or "").strip().lower()
    if exch in {"SH", "SZ", "BJ", "CSI", "CNI", "SI", "HUAZHENG", "SSI"}:
        market = "CN"
    elif exch in {"HK", "HI"}:
        market = "HK"
    elif exch in {"US", "GI"}:
        market = "US"
    elif exch == "OF":
        market = "OF"
    else:
        market = exch or "CN"

    if atype in {"benchmark", "sw1", "global_index"}:
        norm_type = "index"
    elif atype in {"hk_stock", "us_stock"}:
        norm_type = "stock"
    elif atype == "derivatives":
        norm_type = "futures"
    else:
        norm_type = atype or "stock"
    return market, norm_type


def _resolve_multi_asset_directory(research_service: Any, orch: Any = None) -> Any:
    if research_service is not None:
        asset_workspace = getattr(research_service, "asset_workspace", None)
        multi = (
            getattr(asset_workspace, "multi_directory", None)
            if asset_workspace is not None
            else None
        )
        if multi is not None and callable(getattr(multi, "search", None)):
            return multi
    if orch is not None:
        getter = getattr(orch, "get_multi_asset_directory", None)
        if callable(getter):
            try:
                multi = getter()
                if multi is not None and callable(getattr(multi, "search", None)):
                    return multi
            except Exception as exc:  # noqa: BLE001 - degrade gracefully
                log.debug(
                    "fingpt_mentions_multi_dir_resolve_skipped",
                    error_type=type(exc).__name__,
                )
    return None


def _watchlist_ticker_rows(research_service: Any) -> list[dict[str, Any]]:
    """Read user's watchlist items so custom ETFs/funds/bonds/commodities also appear in mentions."""
    if research_service is None:
        return []
    asset_workspace = getattr(research_service, "asset_workspace", None)
    list_watchlists = getattr(asset_workspace, "list_watchlists", None)
    if not callable(list_watchlists):
        return []
    try:
        watchlists = list_watchlists() or []
    except Exception as exc:  # noqa: BLE001 - degrade gracefully
        log.debug("fingpt_mentions_watchlists_skipped", error_type=type(exc).__name__)
        return []
    rows: list[dict[str, Any]] = []
    for wl in watchlists:
        if not isinstance(wl, dict):
            continue
        for item in wl.get("items") or []:
            if not isinstance(item, dict):
                continue
            symbol = str(item.get("asset") or item.get("symbol") or "").strip()
            name = str(item.get("name") or symbol).strip()
            if not symbol:
                continue
            suffix = symbol.rsplit(".", 1)[-1].upper() if "." in symbol else ""
            market = str(item.get("market") or "").strip().upper()
            if not market:
                market = (
                    "CN"
                    if suffix in {"SH", "SZ", "BJ", "CSI", "SI", "CNI", "SSI"}
                    else (
                        "HK"
                        if suffix in {"HK", "HI"}
                        else "US" if suffix in {"US", "GI"} else suffix or "CN"
                    )
                )
            rows.append(
                {
                    "symbol": symbol,
                    "code": str(item.get("code") or symbol.split(".")[0]),
                    "name": name,
                    "market": market,
                    "asset_type": str(item.get("asset_type") or "stock"),
                    "pinyin_abbr": str(item.get("pinyin_abbr") or pinyin_abbr(name)),
                }
            )
    return rows


def search_tickers_for_mentions(
    query: str,
    *,
    research_service: Any = None,
    orch: Any = None,
    limit: int = DEFAULT_MENTION_LIMIT,
) -> list[dict[str, Any]]:
    """Search across live MarketDirectory (stocks/indices), watchlists, and multi-asset catalog."""
    bounded = _clamp_limit(limit)
    q_clean = str(query or "").strip()
    q_low = q_clean.lower()
    # Map canonical symbol -> (score, source_priority, neg_order, formatted_item)
    # source_priority: 3=live directory, 2=user watchlist, 1=curated multi-asset catalog, 0=6-digit synthesis
    candidates: dict[str, tuple[int, int, int, dict[str, Any]]] = {}

    def _upsert(score: int, priority: int, order: int, item: dict[str, Any]) -> None:
        sym_key = str(item["symbol"]).upper()
        rank = (score, priority, -order)
        existing = candidates.get(sym_key)
        if existing is None or rank > (existing[0], existing[1], existing[2]):
            candidates[sym_key] = (score, priority, -order, item)

    # 1. Query live MarketDirectory (asset_workspace.directory, fallback assets.directory)
    directory = _resolve_asset_directory(research_service)
    if directory is not None and q_clean:
        try:
            payload = directory.search(q_clean, limit=max(bounded, 16))
            raw_items = payload.get("items") if isinstance(payload, dict) else []
            for idx, row in enumerate(raw_items or []):
                if not isinstance(row, dict):
                    continue
                symbol = str(row.get("asset") or row.get("symbol") or "").strip()
                if not symbol:
                    continue
                name = str(row.get("name") or symbol)
                code = str(row.get("code") or symbol.split(".")[0])
                market = str(row.get("market") or row.get("exchange") or "CN")
                asset_type = str(row.get("asset_type") or "stock")
                row_score = _score_ticker_row(
                    {
                        "symbol": symbol,
                        "code": code,
                        "name": name,
                        "pinyin_abbr": row.get("pinyin_abbr"),
                        "aliases": row.get("aliases"),
                    },
                    q_low,
                )
                # Preserve directory's own ranking even when matched via polyphonic or provider alias
                effective_score = max(row_score, max(520, 760 - idx * 15))
                _upsert(
                    effective_score,
                    4,
                    idx,
                    _format_ticker_item(
                        symbol=symbol,
                        code=code,
                        name=name,
                        market=market,
                        asset_type=asset_type,
                    ),
                )
        except Exception as exc:  # noqa: BLE001 - mentions search must degrade gracefully
            log.debug(
                "fingpt_mentions_directory_fallback",
                error_type=type(exc).__name__,
            )

    # 1b. Query local WorkDisk unified lake dim_assets cache (<1ms, 51K+ A/HK/US/ETF/Index/Fund/Bond)
    local_reader = _resolve_local_reader(research_service)
    if local_reader is not None and q_clean:
        try:
            lake_rows = local_reader.search_lake_assets_cached(q_clean, limit=max(bounded, 16))
            for idx, row in enumerate(lake_rows or []):
                if not isinstance(row, dict):
                    continue
                symbol = str(row.get("symbol") or "").strip()
                if not symbol:
                    continue
                name = str(row.get("name") or symbol)
                code = str(row.get("code") or symbol.split(".")[0])
                market, asset_type = _normalize_lake_market_and_type(
                    str(row.get("exchange") or ""),
                    str(row.get("asset_type") or ""),
                )
                row_score = _score_ticker_row(
                    {
                        "symbol": symbol,
                        "code": code,
                        "name": name,
                        "pinyin_abbr": row.get("pinyin_abbr"),
                    },
                    q_low,
                )
                effective_score = max(row_score, max(500, 740 - idx * 15))
                _upsert(
                    effective_score,
                    3,
                    idx,
                    _format_ticker_item(
                        symbol=symbol,
                        code=code,
                        name=name,
                        market=market,
                        asset_type=asset_type,
                    ),
                )
        except Exception as exc:  # noqa: BLE001 - mentions search must degrade gracefully
            log.debug(
                "fingpt_mentions_local_lake_fallback",
                error_type=type(exc).__name__,
            )

    # 2. User watchlist entries (high priority for both empty `@` and active queries)
    for idx, row in enumerate(_watchlist_ticker_rows(research_service)):
        score = 80 if not q_clean else _score_ticker_row(row, q_low)
        if score > 0:
            _upsert(
                score + (40 if q_clean else 0),
                3,
                idx,
                _format_ticker_item(
                    symbol=row["symbol"],
                    code=row["code"],
                    name=row["name"],
                    market=row["market"],
                    asset_type=row["asset_type"],
                ),
            )

    # 3. Curated multi-asset benchmark catalog (core indices, flagship ETFs, commodities, futures, blue chips)
    # Give benchmark hits a modest relevance bonus so flagship ETFs/indices (e.g. 000300.SH, 510300.SH)
    # stay ahead of dozens of follower ETFs sharing the same pinyin prefix (e.g. `@hs300`).
    for idx, row in enumerate(_FALLBACK_TICKERS):
        score = _score_ticker_row(row, q_low)
        if score > 0:
            bonus = 100 if q_clean and score >= 650 else (20 if q_clean else 0)
            _upsert(
                score + bonus,
                2,
                idx,
                _format_ticker_item(
                    symbol=row["symbol"],
                    code=row["code"],
                    name=row["name"],
                    market=row["market"],
                    asset_type=row["asset_type"],
                ),
            )

    # 4. Full-market CN ETF + public fund + active convertible bond directory (31K+ securities)
    multi_directory = _resolve_multi_asset_directory(research_service, orch=orch)
    if multi_directory is not None and q_clean:
        try:
            multi_rows = multi_directory.search(q_clean, limit=max(bounded, 16))
            for idx, row in enumerate(multi_rows or []):
                if not isinstance(row, dict):
                    continue
                symbol = str(row.get("symbol") or "").strip()
                if not symbol:
                    continue
                score = int(row.get("_score") or _score_ticker_row(row, q_low))
                if score > 0:
                    formatted = _format_ticker_item(
                        symbol=symbol,
                        code=str(row.get("code") or symbol.split(".")[0]),
                        name=str(row.get("name") or symbol),
                        market=str(row.get("market") or "CN"),
                        asset_type=str(row.get("asset_type") or "fund"),
                    )
                    sym_key = symbol.upper()
                    existing = candidates.get(sym_key)
                    if existing is not None and existing[1] == 2:
                        # Keep flagship benchmark ranking score, but prefer official live name (with fund manager)
                        candidates[sym_key] = (
                            max(existing[0], score),
                            existing[1],
                            existing[2],
                            formatted,
                        )
                    else:
                        _upsert(score, 1, idx, formatted)
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            log.debug("fingpt_mentions_multi_directory_fallback", error_type=type(exc).__name__)

    # 5. Direct 6-digit ETF / index / bond / public fund synthesis when exact code is typed
    if q_clean:
        for idx, (score, row) in enumerate(_synthesize_six_digit_multi_assets(q_low)):
            sym_key = str(row["symbol"]).upper()
            if sym_key not in candidates:
                _upsert(
                    score,
                    0,
                    idx,
                    _format_ticker_item(
                        symbol=row["symbol"],
                        code=row["code"],
                        name=row["name"],
                        market=row["market"],
                        asset_type=row["asset_type"],
                    ),
                )

    ranked = sorted(
        candidates.values(),
        key=lambda entry: (entry[0], entry[1], entry[2]),
        reverse=True,
    )
    # Deduplicate alias pairs where directory returns bare `HSI` and catalog has `HSI.HI`
    final_items: list[dict[str, Any]] = []
    seen_code_type: set[tuple[str, str]] = set()
    for _, _, _, item in ranked:
        dedupe_key = (item["code"].upper(), item["asset_type"])
        if dedupe_key in seen_code_type:
            continue
        seen_code_type.add(dedupe_key)
        final_items.append(item)
        if len(final_items) >= bounded:
            break
    return final_items


def search_session_files_for_mentions(
    orch: Any,
    *,
    session_id: str | None,
    query: str,
    limit: int = DEFAULT_MENTION_LIMIT,
) -> list[dict[str, Any]]:
    """List matching files in the specified external-harness session workspace (empty on missing/invalid sid)."""
    bounded = _clamp_limit(limit)
    sid = str(session_id or "").strip()
    if not sid or orch is None:
        return []
    try:
        orch._assert_external_session_row(sid)
        files = orch._workspace(sid).list_files()
    except (StoreError, OSError, ValueError, AttributeError):
        return []

    q_low = str(query or "").strip().lower()
    matched: list[tuple[int, float, dict[str, Any]]] = []
    for item in files:
        if not isinstance(item, dict):
            continue
        rel_path = str(item.get("path") or "").strip()
        name = str(item.get("name") or rel_path).strip()
        if not rel_path:
            continue
        score = 10
        if q_low:
            name_low = name.lower()
            path_low = rel_path.lower()
            if name_low == q_low or path_low == q_low:
                score = 100
            elif name_low.startswith(q_low):
                score = 80
            elif q_low in name_low:
                score = 60
            elif q_low in path_low:
                score = 40
            else:
                continue
        matched.append(
            (
                score,
                float(item.get("modified_at") or 0.0),
                {
                    "kind": "session_file",
                    "id": rel_path,
                    "path": rel_path,
                    "name": name,
                    "title": name,
                    "category": str(item.get("category") or "artifacts"),
                    "size_bytes": max(0, int(item.get("size_bytes") or 0)),
                    "subtitle": rel_path,
                },
            )
        )
    matched.sort(key=lambda tup: (tup[0], tup[1]), reverse=True)
    return [entry for _, _, entry in matched[:bounded]]


async def search_mentions(
    orch: Any,
    *,
    query: str = "",
    session_id: str | None = None,
    limit: int = DEFAULT_MENTION_LIMIT,
    research_service: Any = None,
    request: Any = None,
) -> dict[str, Any]:
    """Unified `@` mentions search across tickers, session files, private knowledge, and internal reports."""
    bounded = _clamp_limit(limit)
    q_clean = str(query or "").strip()[:120]
    effective_research = research_service or getattr(orch, "_research_service", None)

    if q_clean:
        multi_directory = _resolve_multi_asset_directory(effective_research, orch=orch)
        ensure_loaded = (
            getattr(multi_directory, "ensure_loaded", None) if multi_directory is not None else None
        )
        if callable(ensure_loaded):
            try:
                await ensure_loaded(timeout=2.5)
            except Exception as exc:  # noqa: BLE001 - never block mentions on refresh failure
                log.debug("fingpt_mentions_multi_dir_wait_skipped", error_type=type(exc).__name__)

    tickers = search_tickers_for_mentions(
        q_clean,
        research_service=effective_research,
        orch=orch,
        limit=bounded,
    )
    session_files = search_session_files_for_mentions(
        orch,
        session_id=session_id,
        query=q_clean,
        limit=bounded,
    )

    knowledge_items: list[dict[str, Any]] = []
    report_items: list[dict[str, Any]] = []
    picker = None
    try:
        picker = orch.get_library_picker(research_service=effective_research)
    except Exception as exc:  # noqa: BLE001 - degrade gracefully
        log.debug("fingpt_mentions_picker_unavailable", error_type=type(exc).__name__)
        picker = None

    if picker is not None:
        try:
            kb_res = await asyncio.wait_for(
                picker.search_knowledge(q_clean, limit=bounded),
                timeout=_KNOWLEDGE_TIMEOUT_SECONDS,
            )
            for row in (kb_res or {}).get("items") or []:
                if not isinstance(row, dict):
                    continue
                sid_val = str(row.get("source_id") or "").strip()
                if not sid_val:
                    continue
                kb_name = str(row.get("kb_name") or "").strip()
                fmt = str(row.get("format") or "document").strip().lower()
                subtitle = (
                    " · ".join(bit for bit in (kb_name, fmt.upper() if fmt else "") if bit)
                    or "私有知识库"
                )
                knowledge_items.append(
                    {
                        "kind": "knowledge",
                        "id": sid_val,
                        "source_id": sid_val,
                        "title": str(row.get("title") or sid_val),
                        "version": str(row.get("version") or "1"),
                        "kb_name": kb_name,
                        "format": fmt,
                        "subtitle": subtitle,
                    }
                )
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            log.debug("fingpt_mentions_knowledge_skipped", error_type=type(exc).__name__)

        try:
            rep_res = picker.search_reports(q_clean, limit=bounded, request=request)
            for row in (rep_res or {}).get("items") or []:
                if not isinstance(row, dict):
                    continue
                sid_val = str(row.get("source_id") or "").strip()
                if not sid_val:
                    continue
                period = str(row.get("period_label") or "").strip()
                fmt = str(row.get("format") or "md").strip().lower()
                subtitle = (
                    " · ".join(bit for bit in (period, fmt.upper() if fmt else "") if bit)
                    or "内部研报库"
                )
                report_items.append(
                    {
                        "kind": "report",
                        "id": sid_val,
                        "source_id": sid_val,
                        "title": str(row.get("title") or sid_val),
                        "version": str(row.get("version") or "draft"),
                        "period_label": period,
                        "format": fmt,
                        "subtitle": subtitle,
                    }
                )
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            log.debug("fingpt_mentions_reports_skipped", error_type=type(exc).__name__)

    return {
        "query": q_clean,
        "tickers": tickers[:bounded],
        "session_files": session_files[:bounded],
        "knowledge": knowledge_items[:bounded],
        "reports": report_items[:bounded],
    }
