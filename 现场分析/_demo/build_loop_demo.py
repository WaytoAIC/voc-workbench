"""造一份「闭环走完是什么样」的演示数据（TikTok 品线用）。对标品不是自家产品，没有自家视频后台，快圈（视频发出去几天内的数据）拿不到真的，所以这里造。

用法：python3 现场分析/_demo/build_loop_demo.py <品线目录>
写两样东西，都带「演示」标记，页面上会标出来：
  数据/loop_demo.json            三张已经在跑的行动卡：一张已复盘（有效）、一张等验证、一张执行中（交给视频复刻）。只放进度和两圈的数字；
                                 选题、要拍什么、参考视频由 loop.py 按真实数据和口径补。
  数据/<对标品>/changes.json      「改动与效果」那条周曲线和改动线（格式和亚马逊版一样）。
造数的原则：量级贴着真实数据走（对标品带货视频真实的每千次播放成交约 $33、评论里提「尺寸比想的小」真实占 5.5%），
           只演示「内容发出去 → 几天内看视频和评论区 → 几周后看商品评论」这条线，不拿它下任何业务结论。
"""
import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
if len(sys.argv) < 2:
    sys.exit(__doc__)
LINE = pathlib.Path(sys.argv[1])
LINE = LINE if LINE.is_absolute() else (ROOT / LINE).resolve()
DATA = LINE / "数据"
CFG = json.loads((LINE / "voc.config.json").read_text(encoding="utf-8"))
OWN = CFG["own"]["asin"]
NOTE = "演示数据：对标品没有自家视频后台，这几张卡的进度和数字是造的，用来讲清闭环走完是什么样。量级贴着真实数据，不拿它下结论。"

cards = [
    {"id": "D-01", "tag": "尺寸比想的小", "action": "做内容说清楚", "status": "已复盘", "demo": True,
     "timeline": [["10-20", "Agent 起草：尺寸放参照物"], ["10-22", "采纳，自己拍 1 条、发给 2 个达人"], ["10-27", "3 条视频发出"], ["11-03", "快圈：看视频和评论区"], ["11-24", "慢圈：看 4 周的商品评论"]],
     "loop": {"published": "10-27", "by": "自己拍 1 条 + 达人 2 条",
              "video": {"title": "铺在门口、马桶前、浴缸边，各有多大", "plays": 6840, "units": 33, "gmv": 312},
              "fast": [["每千次播放带来的成交", "$45.6", "之前的带货视频 $32.8", "good"],
                       ["评论区里问尺寸的", "41 条里 2 条", "之前 37 条里 9 条", "good"],
                       ["评论区里求链接、想买的", "41 条里 15 条", "之前 37 条里 8 条", "good"],
                       ["评论区里质疑的", "41 条里 3 条", "之前 37 条里 4 条", "plain"]],
              "slow": {"metric": "评论里提「尺寸比想的小」的占比", "before": "6.1%", "after": "3.1%", "weeks": "发布后 4 周", "n": "发布后 4 周 62 条新评论里 2 条"},
              "judgement": "有效",
              "review": "有参照物以后，评论区几乎没人再问尺寸，商品评论里嫌小的也少了一半。这种拍法写进给达人的固定要求。"}},
    {"id": "D-02", "tag": "_回答", "action": "用视频回答", "status": "等验证", "demo": True, "title": "回复评论：这块垫子能不能机洗",
     "timeline": [["11-18", "评论区一周内 7 个人问能不能机洗"], ["11-20", "采纳，用「回复评论」的形式拍"], ["11-24", "视频发出"], ["12-01", "快圈：看视频和评论区"], ["12-22", "慢圈：到期看商品评论"]],
     "loop": {"published": "11-24", "by": "自己拍",
              "video": {"title": "回复 @买家：扔进洗衣机，拿出来再铺上", "plays": 3920, "units": 21, "gmv": 198},
              "fast": [["每千次播放带来的成交", "$50.5", "之前的带货视频 $32.8", "good"],
                       ["评论区里再问能不能机洗的", "一周 1 条", "之前一周 7 条", "good"],
                       ["评论区里求链接、想买的", "28 条里 9 条", "之前 37 条里 8 条", "good"]],
              "slow": {"metric": "评论里提「不好清洗」「容易脏、粘毛」的占比", "before": "5.2%", "after": "到 12-22 再看", "weeks": "发布后 4 周", "n": ""},
              "judgement": None, "review": ""}},
    {"id": "D-03", "tag": "防滑不跑", "action": "做内容放大", "status": "执行中", "demo": True,
     "timeline": [["12-02", "Agent 起草：防滑拍给人看"], ["12-04", "采纳，交给视频复刻"], ["12-08", "视频复刻出了第一版，2 个镜头没通过验收，返工中"], ["12-12", "计划发出"]],
     "loop": {"published": None, "by": "视频复刻（照参考视频的结构生成）",
              "video": None, "fast": [], "slow": {"metric": "评论里夸「防滑不跑」的占比", "before": "13.1%", "after": "发出后再看", "weeks": "发布后 4 周", "n": ""},
              "judgement": None, "review": "", "progress": "视频复刻工作台里：故事板 6 个镜头，4 个已通过，「穿袜子踩着推」和「背面防滑层特写」两个镜头返工中。"}},
]
(DATA / "loop_demo.json").write_text(json.dumps({"note": NOTE, "cards": cards}, ensure_ascii=False, indent=1), encoding="utf-8")

weeks = ["8/31", "9/7", "9/14", "9/21", "9/28", "10/5", "10/12", "10/19", "10/26", "11/2", "11/9", "11/16", "11/23", "11/30"]
values = [6.2, 5.8, 6.5, 6.0, 5.6, 6.3, 5.9, 6.1, 5.2, 4.1, 3.4, 2.9, 3.3, 2.6]
changes = {
    "_说明": NOTE + "（_demo/build_loop_demo.py 生成：周曲线和改动线都是示意。）",
    "demo": True, "asOf": "2026-12-06", "metric": "评论里说「尺寸比想的小」的比例（示意）",
    "weeks": weeks, "values": values,
    "marks": [{"w": 8.14, "t": "参照物视频", "r": "good", "act": "D-01", "date": "10-27"},
              {"w": 12.14, "t": "回复评论", "r": "plain", "act": "D-02", "date": "11-24"}],
    "bands": [{"w": 12.5, "t": "黑五"}],
    "results": [{"chip": ["good", "有效"], "title": "尺寸放参照物（3 条视频）", "text": "发出后一周，评论区问尺寸的从 37 条里 9 条降到 41 条里 2 条；4 周后商品评论里嫌小的从 6.1% 降到 3.1%。", "act": "D-01"},
                {"chip": ["plain", "等验证"], "title": "回复评论：能不能机洗", "text": "发出后一周，再问能不能机洗的从 7 条降到 1 条；商品评论要到 12-22 才看得出。", "act": "D-02"},
                {"chip": ["plain", "执行中"], "title": "防滑拍给人看（交给视频复刻）", "text": "故事板 6 个镜头，4 个已通过，计划 12-12 发出。", "act": "D-03"}],
}
(DATA / OWN / "changes.json").write_text(json.dumps(changes, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"演示数据：{len(cards)} 张在跑的行动卡 → {DATA / 'loop_demo.json'}；周曲线 → {DATA / OWN / 'changes.json'}")
