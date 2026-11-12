/* All records, source excerpts and receipts in this file are synthetic TEST_ONLY fixtures. */
(function (global) {
  "use strict";
  function makeRecord(id, name, noun, owner, status, amount) {
    const contract = noun === "合同",
      prefix = contract ? "合同" : "案件";
    const sources = [
      {
        id: id + "-ledger",
        title: contract ? "合同要素台账" : "业务台账",
        body:
          name +
          "，编号 " +
          id +
          "。金额 " +
          amount +
          " 万元。此文本为合成示例，不对应真实客户或交易。",
        meta: "合成资料 · 2026-11-06 · 示例 v1",
      },
      {
        id: id + "-material",
        title: contract ? "合同草稿第 2 条" : "权证示例第 2 页",
        body: contract
          ? "借款金额以合同要素台账为准；履行期限已修订，尚需核对保证责任期间。"
          : "被担保债权数额 1,300 万元，与台账 1,280 万元存在差异。本页仅用于演示差异核验。",
        meta: "合成原件摘录 · 示例 v1",
      },
      {
        id: id + "-visit",
        title: contract ? "业务补充说明" : "外访记录 11月4日",
        body: contract
          ? "经办已补充用途说明；保证责任条款尚需法务核对，AI 不替代审查意见。"
          : "现场记录已补充。客户提到月底可能还款，尚未提供金额和书面安排。",
        meta: "合成记录 · 不构成业务结论",
      },
    ];
    const facts = [
      {
        title: contract ? "已提供的业务要素" : "台账事实",
        text: contract
          ? "借款用途与金额已有出处，签署主体仍需对照原件核对。"
          : "本金余额、资料版本和经办记录可以在原件中核对。",
        sourceId: id + "-ledger",
      },
      {
        title: "仍需你判断",
        text: contract
          ? "保证责任期间的表述与业务要求存在差异，请核对后填写审阅意见。"
          : "材料值和台账值存在差异，请保留两处来源并说明采用依据。",
        sourceId: id + "-material",
      },
      {
        title: "最近补充",
        text: contract
          ? "经办已补充用途说明，当前等待法务意见。"
          : "已补充现场记录；客户口头意向尚待书面确认。",
        sourceId: id + "-visit",
      },
    ];
    const fields = [
      {
        id: "subject",
        label: contract ? "签署主体" : "债务人",
        extracted: name,
        recordValue: name,
        difference: false,
        sourceId: id + "-ledger",
      },
      {
        id: "amount",
        label: contract ? "合同金额" : "担保债权金额",
        extracted: contract ? amount + " 万元" : "1,300 万元",
        recordValue: amount + " 万元",
        difference: !contract,
        sourceId: id + "-material",
      },
      {
        id: "term",
        label: contract ? "保证责任期间" : "登记日期",
        extracted: contract ? "主债务履行期满后两年" : "2025-03-21",
        recordValue: contract ? "待法务核对" : "2025-03-21",
        difference: contract,
        sourceId: id + "-material",
      },
      {
        id: "version",
        label: "材料版本",
        extracted: "第 3 版",
        recordValue: "第 3 版",
        difference: false,
        sourceId: id + "-visit",
      },
    ];
    return {
      record: {
        id,
        name,
        code: (contract ? "CT" : "FA") + "-2026-" + id.toUpperCase(),
        owner,
        status,
        stageIndex: 2,
        metrics: [
          {
            label: contract ? "合同金额" : "本金余额",
            value: amount,
            unit: "万元",
            caption: "合成台账示例",
          },
          {
            label: "资料版本",
            value: "3",
            unit: "版",
            caption: "当前待核对版本",
          },
          {
            label: "待核对事项",
            value: "2",
            unit: "项",
            caption: "保留差异及来源",
            tone: "brand",
          },
          {
            label: "已补充材料",
            value: "6",
            unit: "份",
            caption: "合成资料示例",
            tone: "success",
          },
        ],
        summary: contract
          ? "我把合同要素、补充说明和条款差异整理在一起了。每一条都附有出处，审查结论由你作出。"
          : "我把本案资料、最近记录和两处差异整理好了。你可以逐项核对来源，再决定下一步办理。",
        facts,
        timeline: [
          { date: "11月6日 10:20", text: prefix + "第 3 版已提交，等待核对。" },
          { date: "11月5日 15:30", text: "经办补充材料，保留原始版本及差异。" },
          { date: "11月4日 09:20", text: "已记录首次核验事项及办理依据。" },
        ],
        materials: [
          {
            id: "main",
            name: contract ? "合同草稿 · 第 3 版" : "抵押登记证明 · 第 2 页",
            meta: "4 项待核对 · 合成材料",
            fields,
          },
          {
            id: "notes",
            name: "业务补充说明",
            meta: "2 项待核对 · 合成材料",
            fields: fields
              .slice(0, 2)
              .map((f) => ({
                ...f,
                id: "note-" + f.id,
                sourceId: id + "-visit",
              })),
          },
        ],
        report: {
          version: "第 3 版 · 合成示例",
          title: contract
            ? name + "借款合同审查记录"
            : "关于" + name + "风险处置方案的审议报告",
          sections: [
            {
              title: "一、基本情况",
              previous:
                name +
                "，业务金额 " +
                amount +
                " 万元。资料截至 2026年10月15日。",
              current:
                name +
                "，业务金额 " +
                amount +
                " 万元。资料截至 2026年10月31日，依据已更新。",
              sourceId: id + "-ledger",
            },
            {
              title: contract ? "二、条款核对" : "二、补充资料",
              previous: contract
                ? "保证责任条款待核对。"
                : "近三个月资料待补充。",
              current: contract
                ? "保证责任期间的表述尚需法务核对，审查意见与原文分别保留。"
                : "经办已补充现场记录，客户意向尚待书面确认。",
              sourceId: id + "-visit",
            },
            {
              title: "三、需要说明的差异",
              previous: "材料与台账差异尚未说明。",
              current: contract
                ? "请核对保证责任期间与业务要求的差异，保留采用依据。"
                : "材料值与台账值均予保留，待经办补充差异原因。",
              sourceId: id + "-material",
            },
          ],
          findings: facts.slice(1),
        },
      },
      sources,
    };
  }
  function fixture(kind) {
    const contract = kind === "contract",
      noun = contract ? "合同" : "案件";
    const defs = contract
      ? [
          ["ct01", "江城智造有限公司", "周敏", "review", "300.00"],
          ["ct02", "远川物流有限公司", "陈宁", "pending", "180.00"],
          ["ct03", "青禾科技有限公司", "赵婷", "active", "520.00"],
        ]
      : [
          ["jc01", "江城恒远机械", "李明", "review", "1,280.00"],
          ["nh02", "南湖纺织", "赵婷", "pending", "860.00"],
          ["xd03", "鑫达商贸", "陈宁", "active", "420.00"],
        ];
    const built = defs.map((d) => makeRecord(d[0], d[1], noun, d[2], d[3], d[4]));
    return {
      config: {
        id: kind,
        name: contract ? "清鉴 · 合同审查" : "清鉴",
        tagline: contract ? "签前核对与文档审阅" : "不良资产清收 · 业务工作台",
        operator: "张华",
        department: contract
          ? "合同管理部 · 审阅人员"
          : "资产保全部 · 管理人员",
        recordNoun: noun,
        assistantName: "小鉴",
        labels: {
          workbench: "工作台",
          list: noun + "台账",
          detail: noun + "详情",
          verify: "材料核验",
          report: contract ? "合同审阅" : "报告审阅",
          capture: contract ? "资料接收" : "现场采集",
        },
        stages: contract
          ? ["要素采集", "条款核对", "专业审查", "意见补正", "签前定稿"]
          : [
              "接管初判",
              "走访尽调",
              "处置方案",
              "日常清收",
              "回款跟踪",
              "结案归档",
            ],
      },
      data: {
        testOnly: true,
        snapshot: "2026年11月6日 星期五 · 数据、来源及办理回执均为合成演示",
        records: built.map((b) => b.record),
        sources: built.flatMap((b) => b.sources),
        metrics: [
          {
            label: contract ? "在审合同" : "在管案件",
            value: contract ? "36" : "128",
            unit: contract ? "份" : "户",
            caption: "当前业务范围 · 合成数据",
          },
          {
            label: contract ? "合同总额" : "本金余额",
            value: contract ? "1.82" : "6.42",
            unit: "亿元",
            caption: "截至10月31日 · 合成台账",
          },
          {
            label: contract ? "本月已完成" : "本月现金回收",
            value: contract ? "18" : "2,316.50",
            unit: contract ? "份" : "万元",
            caption: "保留期间与统计口径",
            tone: "success",
          },
          {
            label: "需要关注",
            value: "4",
            unit: "项",
            caption: "待审阅、待补充及受阻",
            tone: "brand",
          },
        ],
        tasks: [
          {
            id: "t1",
            recordId: defs[0][0],
            title: contract
              ? "合同第 3 版已重新提交"
              : "方案审议报告第 3 版已重新提交",
            meta: "今天 10:20 · 待你审阅",
            status: "review",
            route: "report",
            action: "去审阅",
          },
          {
            id: "t2",
            recordId: defs[1][0],
            title: contract
              ? "保证责任期间待补充核对依据"
              : "抵押材料缺少关键登记页",
            meta: "11月7日前补齐",
            status: "pending",
            route: "verify",
            action: "核验",
          },
          {
            id: "t3",
            recordId: defs[1][0],
            title: contract
              ? "法务补充意见尚未收到"
              : "现场核查受阻，待补充记录",
            meta: "经办已记录问题与来源",
            status: "blocked",
            route: "detail",
            action: "查看",
          },
          {
            id: "t4",
            recordId: defs[2][0],
            title: contract
              ? "核对签前资料与审查记录"
              : "核对最新到账与还款承诺",
            meta: "下一步由经办确认",
            status: "active",
            route: "detail",
            action: "跟进",
          },
        ],
      },
    };
  }
  function createDemoAdapter(id, options) {
    const key = "qingjian:demo:v1:" + id,
      opts = options || {};
    let memory = null;
    function read() {
      try {
        return JSON.parse(localStorage.getItem(key) || "null") || memory;
      } catch (_) {
        return memory;
      }
    }
    function save(draft) {
      memory = JSON.parse(JSON.stringify(draft));
      let local = false;
      try {
        localStorage.setItem(key, JSON.stringify(memory));
        local = true;
      } catch (_) {}
      return {
        ok: true,
        testOnly: true,
        scope: local ? "browser-local" : "session",
        message: local
          ? "已保存到本机演示草稿（TEST_ONLY），未发送到业务系统。"
          : "已保存到当前会话（TEST_ONLY），浏览器未允许本机存储。",
      };
    }
    function delay(signal) {
      return new Promise((resolve, reject) => {
        const timer = setTimeout(resolve, 450);
        if (signal)
          signal.addEventListener(
            "abort",
            () => {
              clearTimeout(timer);
              reject(new DOMException("已取消", "AbortError"));
            },
            { once: true },
          );
      });
    }
    return {
      testOnly: true,
      storageKey: key,
      readDraft: read,
      async saveDraft(draft) {
        if (opts.failSave)
          throw new Error("演示保存失败，草稿仍保留在当前页面。");
        return save(draft);
      },
      async saveVerification(payload) {
        return save(payload.draft);
      },
      async submitReview(payload) {
        if (opts.failSubmit)
          throw new Error("演示提交失败，审阅意见与补正期限已保留。");
        if (!payload.decision.comment.trim())
          return { ok: false, message: "意见内容不能为空。" };
        return {
          ...save(payload.draft),
          receiptId: "TEST_ONLY-" + id + "-" + payload.recordId,
        };
      },
      async recognize({ exampleMaterial }) {
        await delay();
        return {
          ok: true,
          testOnly: true,
          scope: "session",
          material: JSON.parse(JSON.stringify(exampleMaterial)),
          message: "已打开预置核对示例，未执行真实 OCR。",
        };
      },
      async assistant({ record, signal }) {
        await delay(signal);
        if (opts.failAssistant) throw new Error("演示服务失败");
        return { testOnly: true, summary: record.summary, facts: record.facts };
      },
    };
  }
  global.QingjianExamples = Object.freeze({
    create: fixture,
    createDemoAdapter,
  });
})(window);
