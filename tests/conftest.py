from __future__ import annotations

import pytest

from xianyu_crawler.session_store import SessionStore


@pytest.fixture
def cookie_rows() -> list[dict[str, object]]:
    return [
        {"name": "unb", "value": "2200000001", "domain": ".goofish.com", "path": "/"},
        {
            "name": "cookie2",
            "value": "cookie2-test",
            "domain": ".goofish.com",
            "path": "/",
        },
        {
            "name": "_m_h5_tk",
            "value": "aaaabbbbccccdddd_1234567890",
            "domain": ".goofish.com",
            "path": "/",
        },
        {
            "name": "_m_h5_tk_enc",
            "value": "encrypted-token",
            "domain": ".goofish.com",
            "path": "/",
        },
        {"name": "t", "value": "tracking-token", "domain": ".goofish.com", "path": "/"},
    ]


@pytest.fixture
def store(tmp_path, cookie_rows) -> SessionStore:
    session_store = SessionStore(tmp_path / "session.json")
    session_store.save_storage_state(
        {"cookies": cookie_rows, "origins": []},
        source="test",
        user_agent="TestBrowser/1.0",
    )
    return session_store


@pytest.fixture
def empty_store(tmp_path) -> SessionStore:
    return SessionStore(tmp_path / "empty-session.json")


def _card(
    item_id: str,
    title: str,
    price: object,
    area: str,
    pic_url: str,
    fish_tags: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "data": {
            "item": {
                "main": {
                    "clickParam": {"args": {"cCatId": "50023914"}},
                    "exContent": {
                        "itemId": item_id,
                        "title": title,
                        "price": price,
                        "area": area,
                        "picUrl": pic_url,
                        "fishTags": fish_tags or {},
                    },
                }
            }
        }
    }


@pytest.fixture
def search_payload() -> dict[str, object]:
    return {
        "api": "mtop.taobao.idlemtopsearch.pc.search",
        "v": "1.0",
        "ret": ["SUCCESS::调用成功"],
        "data": {
            "resultList": [
                _card(
                    "111",
                    "<span>iPhone</span> 15 Pro 256G 国行",
                    [
                        {"type": "sign", "text": "¥"},
                        {"type": "integer", "text": "4"},
                        {"type": "integer", "text": "999"},
                        {"type": "decimal", "text": ".00"},
                    ],
                    "广东 深圳",
                    "//img.alicdn.com/bao/uploaded/item-111.jpg",
                    {
                        "r1": {"tagList": [{"data": {"content": "包邮"}}]},
                        "r4": {"tagList": [{"data": {"content": "验货宝"}}]},
                        "r2": [
                            {"text": "个人闲置"},
                            {"data": {"content": "包邮"}},
                        ],
                    },
                ),
                # 同一商品 ID 的重复卡片
                _card("111", "重复卡片", "1", "未知", "", {}),
                {
                    "data": {
                        "item": {
                            "main": {
                                "clickParam": {"args": {}},
                                "exContent": {
                                    "itemId": "222",
                                    "title": "机械键盘 87 键",
                                    "price": "88.50",
                                    "priceText": "¥88.50",
                                    "area": "浙江 杭州",
                                    "picUrl": "https://img.alicdn.com/bao/uploaded/item-222.jpg",
                                    "fishTags": {},
                                },
                            }
                        }
                    }
                },
                # 广告位/畸形卡片
                {"data": {"item": {"main": {"exContent": {"title": "没有 ID"}}}}},
            ],
            "resultInfo": {"searchResControlFields": {"numFound": 59}},
        },
    }


@pytest.fixture
def detail_payload() -> dict[str, object]:
    return {
        "api": "mtop.taobao.idle.pc.detail",
        "v": "1.0",
        "ret": ["SUCCESS::调用成功"],
        "data": {
            "itemDO": {
                "itemId": 1234567890123,
                "title": "iPhone 15 Pro 256G 国行 原色钛金属",
                "desc": "国行正品，电池健康 98%<br>支持验货宝",
                "richTextDesc": (
                    '[{"type":"paragraph","children":['
                    '{"type":"text","text":"富文本描述第一段"}]},'
                    '{"type":"paragraph","children":['
                    '{"type":"text","text":"富文本描述第二段"}]}]'
                ),
                "soldPrice": "4999.00",
                "originalPrice": "5999",
                "priceUnit": "",
                "priceTextTags": [{"text": "30人想要"}],
                "priceRelativeTags": [{"text": "累计降价10%"}],
                "promotionPriceDO": {
                    "promotionName": "限时降价",
                    "promotionDesc": "比发布时便宜 100 元",
                    "promotionPriceMin": "4899",
                    "promotionPriceTag": "已降价",
                },
                "transportFee": "0.00",
                "quantity": 1,
                "soldCnt": 2,
                "itemStatusStr": "在线",
                "itemStatus": 0,
                "browseCnt": 123,
                "wantCnt": 10,
                "wantCntUnit": "人想要",
                "collectCnt": 7,
                "favorCnt": 99,
                "interactFavorCnt": 3,
                "gmtCreate": 1700000000000,
                "categoryId": 50023914,
                "descTag": "几乎全新",
                "cpvLabels": [
                    {
                        "propertyName": "成色",
                        "valueName": "几乎全新",
                        "propertyId": 1,
                        "valueId": 2,
                    },
                    {
                        "propertyName": "品牌",
                        "valueName": "Apple/苹果",
                        "propertyId": 3,
                        "valueId": 4,
                    },
                ],
                "imageInfos": [
                    {
                        "url": "//img.alicdn.com/bao/uploaded/detail-1.jpg",
                        "major": True,
                        "widthSize": 1200,
                        "heightSize": 900,
                        "type": 0,
                        "photoSearchUrl": "//img.alicdn.com/photo-search-1",
                    },
                    {
                        "url": "https://img.alicdn.com/bao/uploaded/detail-2.jpg",
                        "major": False,
                        "widthSize": 800,
                        "heightSize": 600,
                    },
                ],
                "videoPlayInfo": {
                    "url": "https://cloud.video.taobao.com/play/u/1/p/1/e/6/t/1/abc.mp4",
                    "coverUrl": "https://img.alicdn.com/cover.jpg",
                },
                "recommendTagList": [{"text": "验货宝"}, {"text": "包邮"}],
                "commonTags": [{"text": "Apple/苹果"}],
                "itemLabelExtList": [{"text": "国行"}],
                "descRelativeTags": [{"text": "个人闲置"}],
                "appraiseInfo": {
                    "serviceDetailTitle": "验货宝",
                    "serviceDescription": "平台验货后发货",
                    "yhbServiceBenefitDesc": "先验后发",
                    "serviceUrl": "https://www.goofish.com/appraise",
                    "category": "YHB",
                },
                "tradeBanners": [
                    {
                        "type": "gameAccountGuarantee",
                        "desc": "游戏账号保障",
                        "jumpLink": "https://www.goofish.com/guarantee",
                    }
                ],
                "uiItemServiceDOList": [
                    {
                        "guaranteeConfigId": "g1",
                        "guaranteeNameSpace": "idle-item-detail",
                    }
                ],
                "itemCatDTO": {"catId": 6000001, "leafId": 6000002},
                "trackParams": {
                    "itemId": "1234567890123",
                    "sellerId": "2200000001",
                    "buyerId": "BUYER-SECRET",
                    "categoryId": "50023914",
                },
                "reportUrl": "https://www.goofish.com/report",
                "shareData": {"shareInfoJsonString": "share-token"},
                "createOrderUrl": "https://www.goofish.com/create-order",
                "somePublicField": {
                    "label": "公开字段",
                    "nested": {
                        "phone": "13800000000",
                        "wechatId": "wx-test",
                        "note": "保留",
                    },
                },
            },
            "sellerDO": {
                "sellerId": 2200000001,
                "nick": "测试卖家",
                "portraitUrl": "//img.alicdn.com/avatar.jpg",
                "city": "广东",
                "publishCity": "广东 深圳",
                "signature": "仅支持平台交易",
                "xianyuSummary": "卖家摘要",
                "userRegDay": 1234,
                "hasSoldNumInteger": 56,
                "itemCount": 3,
                "newGoodRatioRate": "99%",
                "replyRatio24h": "95%",
                "replyInterval": "10分钟",
                "avgReply30dLong": "12.5",
                "lastVisitTime": "刚刚来过",
                "zhimaAuth": True,
                "zhimaLevelInfo": {"levelCode": "A", "levelName": "信用极好"},
                "remarkDO": {
                    "sellerGoodRemarkCnt": 100,
                    "sellerDefaultRemarkCnt": 2,
                    "sellerBadRemarkCnt": 1,
                },
                "idleFishCreditTag": {
                    "iconUrl": "//img.alicdn.com/credit.png",
                    "lottieUrl": "https://img.alicdn.com/credit.json",
                },
                "levelTags": [
                    {
                        "iconUrl": "//img.alicdn.com/level.png",
                        "trackParams": {"sellerLevel": "L5"},
                    }
                ],
                "identityTags": [
                    {
                        "text": "实名认证",
                        "iconUrl": "//img.alicdn.com/identity.png",
                        "link": "https://www.goofish.com/identity",
                        "trackParams": {"appearTrackName": "x"},
                    }
                ],
                "sellerInfoTags": [{"text": "百分百好评", "iconUrl": "//img.alicdn.com/good.png"}],
                "sellerBizTags": [{"text": "专业卖家", "iconUrl": "//img.alicdn.com/biz.png"}],
                "sellerItems": [
                    {
                        "itemId": 987,
                        "text": "其他商品",
                        "link": "https://www.goofish.com/item?id=987",
                        "iconUrl": "https://img.alicdn.com/other.jpg",
                        "trackParams": {"bucket": "x"},
                    }
                ],
                "phone": "13800000000",
                "trackParams": {"sellerLevel": "L5", "pageUserId": "2200000001"},
            },
            "trackParams": {
                "itemId": "1234567890123",
                "sellerId": "2200000001",
                "buyerId": "BUYER-SECRET",
                "categoryId": "50023914",
            },
            "serverTime": "1700000000000",
            "buyerDO": {"userId": "BUYER-SECRET", "nick": "买家"},
            "b2cBuyerDO": {"favored": False},
            "commerceDO": {"price": "4999"},
            "configInfo": {"internal": "ignore"},
        },
    }


@pytest.fixture
def rate_payload() -> dict[str, object]:
    def _review(
        rate_id: int,
        rate: int,
        content: str,
        tag: str,
        **extra: object,
    ) -> dict[str, object]:
        card_data: dict[str, object] = {
            "rateId": rate_id,
            "rate": rate,
            "feedback": content,
            "gmtCreate": "2026-12-06 14:24:08",
            "rateTagList": [{"text": tag}],
            "raterUserNick": f"SECRET_NICK_{rate_id}",
            "raterHeadImg": f"https://img.alicdn.com/SECRET_AVATAR_{rate_id}.jpg",
            "ipAddress": f"SECRET_IP_{rate_id}",
            "itemId": 1234567890123 if rate == 0 else 0,
        }
        card_data.update(extra)
        return {"cardType": 1040, "cardData": card_data}

    return {
        "api": "mtop.idle.web.trade.rate.list",
        "v": "1.0",
        "ret": ["SUCCESS::调用成功"],
        "data": {
            "totalCount": "3",
            "nextPage": "true",
            "rateTabDOList": [
                {"tabType": 0, "tabName": "全部"},
                {"tabType": 1, "tabName": "好评", "tabCount": 2},
                {"tabType": 3, "tabName": "有图", "tabCount": 1},
                {"tabType": 1, "tabName": "好评", "tabCount": 2},
                {"tabType": 4, "tabName": ""},
            ],
            "cardList": [
                _review(
                    9001,
                    0,
                    "描述不符，有瑕疵<br>和划痕 &amp; 污渍",
                    "买家",
                    pictCdnUrlList=[
                        "//img.alicdn.com/review-1.jpg",
                        "https://img.alicdn.com/review-2.jpg",
                    ],
                    dimensionContext=[
                        {"tag": "描述相符", "desc": "较差"},
                        {"tag": "沟通体验", "desc": "一般"},
                    ],
                    appendRateList=[
                        {
                            "desc": "3 天后追评",
                            "feedback": "卖家仍未处理",
                            "picUrls": ["//img.alicdn.com/append-1.jpg"],
                        }
                    ],
                    hostAppendRate={
                        "feedback": "已联系买家处理",
                        "gmtCreate": "2026-12-07 10:00:00",
                        "picUrls": ["//img.alicdn.com/reply-1.jpg"],
                        "rateTagList": [{"text": "卖家"}],
                        "raterUserNick": "SECRET_REPLIER",
                    },
                ),
                _review(9002, 1, "沟通顺畅，发货很快", "卖家"),
                # 与上一条 rateId 相同：解析时应按评价 ID 去重。
                _review(9002, 1, "重复卡片", "卖家"),
                {"cardType": 9999, "cardData": {"rateId": 9003, "rate": 0, "feedback": "非评价卡片"}},
            ],
        },
    }


@pytest.fixture
def sku_payload() -> dict[str, object]:
    return {
        "api": "mtop.taobao.idle.trade.common.sku.selector",
        "v": "1.0",
        "ret": ["SUCCESS::调用成功"],
        "data": {
            "components": [
                {
                    "render": "skuItemInfo",
                    "data": {
                        "mainPicUrl": "//img.alicdn.com/main.jpg",
                        "priceRangeTitle": [{"content": "¥80"}],
                    },
                },
                {
                    "render": "specificationInfo",
                    "data": [
                        {
                            "specificationId": "spec-style",
                            "specificationName": "款式",
                            "specificationList": [
                                {"id": "opt-cpu", "value": "酷睿I5-4570"},
                                {"id": "opt-board", "value": "技嘉B85M-D3H"},
                                {"id": "opt-combo", "value": "CPU+主板"},
                            ],
                        }
                    ],
                },
                {
                    "render": "quantityInfo",
                    "data": {"quantityAdjust": "false"},
                },
            ],
            "skuInfo": {
                "opt-board": {
                    "skuId": "sku-board",
                    "quantity": "0",
                    "skuPrice": "120.00",
                    "skuPicUrl": "//img.alicdn.com/board.jpg",
                    "promotionPriceName": "",
                },
                "opt-cpu": {
                    "skuId": "sku-cpu",
                    "quantity": "2",
                    "skuPrice": "80.00",
                    "skuPicUrl": "//img.alicdn.com/cpu.jpg",
                    "promotionPriceName": "限时价",
                    "stepPaymentPrice": "10.00",
                },
                "opt-combo": {
                    "skuId": "sku-combo",
                    "quantity": "1",
                    "skuPrice": "199.00",
                    "stepPaymentPrice": "20.00",
                },
            },
        },
    }
