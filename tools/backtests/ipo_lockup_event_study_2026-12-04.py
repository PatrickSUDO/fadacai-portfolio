r"""美股新上市股票：上市後、閉鎖期到期前後、到期後撿便宜——事前登記的事件研究（2026-12-04）

==================================================================================================
事前登記（PRE-REGISTRATION）
這段文字寫於讀取任何一筆價格、成交量、報酬之前。
寫的時候只看過：三張表的欄位、每個代號的第一筆與最後一筆價格「日期」與筆數、
代號與公司名稱、ipo_date 的有無與它和第一筆日期的差距、各上市年度的候選檔數、
同一天開始有價格的代號數（用來發現資料商的假起始日）。
沒有看過任何價格水準、成交量、波動或報酬。
這段文字的 sha256 在首跑之前另存於輸出資料夾（prereg_sha256.txt），程式每次執行都會比對。
之後若加任何東西，一律放在「事後探索」，分開報告，分開計數，不影響判定。
==================================================================================================

一、問題與使用者
  使用者是美國券商的散戶：只做多、不開槓桿、實務上不能放空、持有不短於一個月、不喜歡頻繁換股。
  目標是贏過 QQQ／VOO／SMH。
  兩個問題：
  (1) 閉鎖期（lock-up，上市後內部人與創投不得賣股的期間，通常 180 天）到期前後的下跌是不是真的。
      對這位使用者它只能當「避開」規則，不是交易：新股借券費高而且資料裡沒有，放空不可行。
  (2) 到期「之後」才買進、抱一個月以上，賺不賺得到超額報酬（俗稱撿便宜）。
  本專案過去大量挖過歷史，所以這裡即使通過也只算「提名去做前瞻測試」，不算證實。
  失敗就寫失敗，不為了過關調整任何設定。
  文獻背景（只讀過摘要與二手整理，當背景不當目標）：
  Field 與 Hanka（2001）：1988–1997 共 1,948 次到期，三天異常報酬約 −1.5%，成交量永久增加約四成，
  有創投持股的更明顯。Ritter 的統計（1980–2024）：上市前營收低於一億美元的新股三年落後大盤約 34 點，
  較大的約落後 3 點。「到期後買進」沒有找到可靠的已發表證據。

二、資料（全部唯讀；不使用 2025-12-31 之後的任何資料）
  價格：fadacai-ranker 的 data/silver/prices_adjusted/prices.parquet（2007-01 起至 2025-12-31，含已下市股票）。
        只有 adjusted_close 是還原值。開盤成交價一律用 open × adjusted_close ÷ close。
  證券主檔：data/silver/security_master/securities.parquet。
  ipo_date：data/silver/eodhd_fundamentals_general/general.parquet（只有約 6,400 檔有這張表）。
  QQQ：data/silver/benchmark_prices/prices.parquet。
  IWO（羅素 2000 成長股 ETF）：這個資料庫沒有，用 yfinance 下載到輸出資料夾的 CSV，日期只到 2025-12-31。
  不碰 data/holdout、data/forward，不在該資料庫寫入任何東西。
  已知缺陷：市值不可靠，完全不用。規模與流動性一律用「每日成交金額」＝未還原收盤價 × 成交股數。
  資料裡沒有閉鎖期到期日、承銷價、流通股數、借券費。

  最重要的限制：到期日是「假設」的。
  U ＝ 第一個交易日加 180 個日曆天之後（含當天）的第一個交易日。
  真實的閉鎖期有 90 天、180 天、分段解禁、提前解禁等各種情況。
  用假設日期會把真正的效果稀釋掉：這裡量到的到期效應是真實效應的下限，不是估計值。

三、交易日曆與價格清理（與結果無關的機械規則）
  交易日曆＝QQQ 有報價的日期。所有「第 N 個交易日」都在這份日曆上數，不在個股自己的資料列上數。
  個股資料列若不在日曆上，丟掉。
  有效資料列：close > 0、adjusted_close > 0、兩者都小於 999,999（資料裡 999999.9999 是填充值）。
  open ≤ 0 或缺值時，該日的開盤價視為缺值，進場改用該日收盤。
  壞點過濾：某一天的還原收盤價同時是「前一個有效值」與「後一個有效值」的 5 倍以上，
  或同時是兩者的五分之一以下（一天的尖刺、隔天完全回復），該日視為缺值。
  個股某日缺值但之後還有資料：沿用前一個有效價（當天報酬為零）。

四、樣本建構（每一步都按上市年度列出剩餘檔數與被移除檔數）
  F0 母體：主檔中交易所為 NYSE、NASDAQ、NYSE MKT、AMEX 的普通股（22,666 個代號）。
  F1 新上市：第一個有效價格日在 2010-01-01 到 2025-06-30 之間。
     價格表從 2007 年開始，所以 2007 年就出現的不算新上市。
  F2 代號形式：先去掉資料商加的尾碼（正則 (_OLD(OLD)*\d*|\d+)$；這些是代號被後人重用的已下市股票，必須保留）。
     去掉尾碼後只留兩種：1 到 4 個英文字母；或 5 個字母且第五碼是 Q、F、Y
     （破產或轉到櫃檯買賣之後的代號，整段上市歷史掛在這個代號下，丟掉會造成倖存者偏誤）。
     其餘全部移除：含連字號的（單位 -U／-UN、認股權證 -WS／-WT、權利 -RI、特別股 -P-、股份類別 -A／-B）、
     其他 5 碼以上的（那斯達克第五碼 U＝單位、W＝認股權證、R＝權利、P/O/N/M/L＝特別股或債、V＝發行前交易、X＝基金…）。
  F3 重複：公司名稱（不分大小寫、非空白、不等於代號）與第一個價格日都相同的，只留資料筆數最多的一個。
  F4 非普通股名稱（名稱轉小寫後比對）：
     \bfunds?\b|\betf\b|\betn\b|term trust|municipal|income trust|closed|income portfolio|allocation trust
     |opportunit\w* trust|dividend trust|high yield trust|sciences? (and technology )?trust|technology trust
     |innovation (&|and) growth trust|investment trust$|infrastructure trust|value trust|go anywhere trust
     |participation trust|managers trust|covington trust|tidal trust|physical \w+ trust|series \d{4}
     |\bnotes?\b|\bnts?\b|debenture|preferred|\bpfd\b|\bpr$|warrant|corp units?|equity units?|\brights?\b
     |\d\s?%|when.issued|ex-distribution|\btest\b|\bcvr\b|144a|\bgdr\b|\belks\b|\bctf\b
     （封閉型基金、債券、特別股、權證、測試代號。房地產信託與有限合夥單位不移除。）
  F5 空白支票公司（SPAC）名稱（名稱轉小寫後比對）：
     acqui|blank\s*check|\bspac\b|merger\s+(corp|co\b|sub|partners)|special\s+purpose
     |capital\s+corp(oration)?\.?,?\s+(i|ii|iii|iv|v|vi|vii|viii|ix|x|\d)\b
     |growth opportunit|(opportunit\w*|transition|impact)\s+(corp|corporation|co|ltd|limited|inc)\b
     |名稱以羅馬數字結尾（I 到 XII，前面不能是句點或字母，後面可接 Inc／Corp／Co／Ltd 與股份類別字樣）
     「Capital Corp」單獨出現不移除（那多半是商業發展公司或不動產金融公司）；後面接編號才移除。
  F6 手足規則：整份主檔（含櫃檯買賣）裡若存在同一個基底代號的單位、認股權證或權利
     （4 碼基底加 U／W／R 成為 5 碼；或任何基底加 -U、-UN、-WS、-WT、-W、-R、-RI、-RT），
     而且那個手足的第一個價格日落在本股第一個價格日的前 400 天到後 1,100 天之內，本股移除。
     理由：SPAC 以及由 SPAC 合併而來的公司幾乎都有掛牌的認股權證；資料商的名稱是現在的名稱，
     合併後已改成營運公司的名字，光靠名稱抓不到。
  F7 價格行為篩選（只用上市後前 60 個交易日、未還原收盤價，至少要有 30 個有效日）：
     (a) 九成以上的收盤價落在 9.50 到 10.70 美元之間，而且每日漲跌幅絕對值的中位數 ≤ 0.6%；或
     (b) 每日漲跌幅絕對值的中位數 ≤ 0.35%（不論價位）。
     符合任一條就移除。信託帳戶裡的 SPAC、債券型商品才會這麼安靜；一般新股的中位數在 1% 以上。
     門檻是事前憑常識訂的，沒有看資料校準。
  F8 ipo_date 規則：有 ipo_date，而且它和第一個價格日相差超過 30 個日曆天（不論早或晚），移除。
     早於第一個價格日＝轉板、換代號、重新掛牌；晚於＝之前在櫃檯或以 SPAC 身分交易。
     兩個方向分開列數字。
  F9 假起始日：同一天開始有價格的候選代號（通過 F2 到 F5 者）達 15 個以上，那一天的全部移除。
     另外直接指定兩天：2014-07-14、2015-01-02。
     （檢視日期與名稱時已看到 2016-01-04 約 90 個、2016-01-27 約 20 個、2015-01-02 有 13 個、2014-07-14 有 11 個，
       名稱多為早已存在的老公司，是資料商的起始日，不是上市日。真正的熱門上市日最多也有 10 到 13 檔，
       所以門檻無法再降；其他日期零星的假起始日抓不到，留給 F10、F11、首日爆量子樣本與人工抽查。）
  F10 第一個收盤價（未還原）低於 5 美元，移除。
  F11 流動性：上市後第 20 到第 120 個交易日的每日成交金額中位數低於 200 萬美元，移除。
      這段期間有效日少於 40 天的也移除（另列檔數）。
  通過 F11 的就是「主樣本」。
  「確認為 IPO」子樣本＝主樣本中 ipo_date 與第一個價格日相差 5 個日曆天以內者。
  「首日爆量」子樣本＝主樣本中第 0 日成交股數 ≥ 第 20 到 120 日成交股數中位數的 3 倍者
     （真正的新股掛牌首日一定爆量；換代號、轉板、資料商假起始日不會。這是我加的，委託規格沒有）。
  另外報告：2020–2021 上市的候選中，被 F5、F6、F7 當成 SPAC 移除的檔數。
  人工抽查：固定亂數種子（20261204），從主樣本抽 20 檔、從「只因 F4 到 F9 被移除、但 F10 與 F11 會通過」的抽 20 檔，
  逐檔用公司名稱判斷（必要時用一般性的公司名稱上網查），估計篩選的錯誤率。抽查只估計錯誤率，不回頭改篩選。
  已知抓不到的：分拆上市、直接上市、沒有掛牌權證的 SPAC 合併案、沒有 ipo_date 的換代號。它們會留在主樣本裡稀釋效果。

五、定義
  第 0 日＝第一個有效價格日。上市年度＝第 0 日的年份。
  U＝第 0 日加 180 個日曆天之後（含）的第一個交易日。U90＝同法但加 90 天（只用於穩健性）。
  異常報酬＝個股報酬 − 對照組報酬。兩邊用同一段日期、同一種價格（收盤對收盤，或開盤進場到收盤）。
  主要對照組＝5 檔「老股」的等權平均（各自買進持有後取平均）。老股的條件：
    交易所為上述四個、代號去尾碼後是 1 到 4 個字母、名稱不符合 F4 與 F5、
    在配對日已經上市滿 756 個交易日（因此必然不在自己上市後 400 個交易日內）、
    配對日未還原收盤價 ≥ 5 美元、配對視窗 60 個交易日中至少 40 天有成交金額。
    在同一個交易所群組內（那斯達克一組；NYSE、NYSE MKT、AMEX 一組），
    取「60 日成交金額中位數」的對數與事件股最接近的 5 檔。
  配對日與事件股的規模量度（都只用配對日當天以前的資料，H-A 例外）：
    H-B、H-C：配對日＝U−11（最早的視窗開始之前）。事件股用截至 U−11 的 60 個交易日的成交金額中位數。
              同一組 5 檔對照股用於 H-B 與 H-C 的所有視窗。
    H-D：配對日＝觸發日。事件股用截至觸發日的 60 個交易日（不含第 0 日，至少 20 個有效日）。
    H-A：配對日＝第 0 日的前一個交易日。事件股上市當天沒有歷史，
         改用它第 20 到 120 日的成交金額中位數（就是 F11 那個數字；這用到了未來的成交量，只影響挑哪幾檔對照股）。
    90 天版本：配對日＝U90−11，事件股用第 1 日到配對日之間最後 60 個交易日（至少 30 個有效日）。
  次要對照：IWO 與 QQQ（同一段日期、同一種價格）。
  下市：視窗內個股（或對照股）的最後一筆價格早於視窗結束日，就用最後一筆價格當作之後都持有現金。
        報告受影響的事件比例，並另外報告「排除這些事件」的結果。
        注意：破產下市的最後一筆價格通常高於股東實際拿回的錢，這會高估報酬。
  視窗結束日晚於 2025-12-31 的事件，該視窗不計（不是當成下市）。
  個股在視窗開始前就已經沒有價格的事件，該視窗不計（列出檔數）。

六、假說與視窗（全部固定）
  H-A（追新股，描述性）：第 0 日收盤買進，到第 21、63、126、252 個交易日收盤的異常報酬。預期方向：負。
  H-B（到期賣壓；是「避開」規則，不是交易）：收盤對收盤的異常報酬，
      [U−10, U−1]（U−11 收盤到 U−1 收盤）、[U, U+5]（U−1 收盤到 U+5 收盤）、[U−10, U+5]（U−11 收盤到 U+5 收盤）。預期方向：負。
      成交量：[U, U+5] 的日均成交股數 ÷ [U−40, U−1] 的日均成交股數，取對數，再減掉 5 檔對照股同一比值的對數平均。
      另列一格 [U+6, U+45] 對 [U−40, U−1]（看量增是不是持續）。
      描述用（不檢定、另外計數）：U−15 到 U+15 每天的平均異常報酬累計與成交量比值，用來看假設的到期日有沒有對到。
  H-C（主要；到期後撿便宜）：U+6 開盤買進，抱 63 個交易日（第 63 個交易日收盤賣出，也就是 U+68 收盤）。
      另做 21、126、252 個交易日。預期方向：正。先驗看法：沒有文獻支持，很可能不成立。
      進場日若沒有有效開盤價，用該日收盤；該日完全沒有資料就往後找最多 5 個交易日，再沒有就不計。
  H-C 分組（事前登記）：
      (i) 依個股自己「第 0 日收盤到 U+5 收盤」的報酬分三等分（跌最多／中間／漲最多）。
          分界點用全體 H-C 事件一起算（事後才知道的分界點，實戰要改成固定百分比，會列出分界值）。
      (ii) 依成交金額（截至 U−11 的 60 日中位數）分三等分（小／中／大），在 U 所屬的日曆年內分，
           因為名目成交金額會隨年代膨脹。
      每組做 21、63、126、252 四個持有期，只對 5 檔老股對照；另算「跌最多 − 漲最多」「小 − 大」的差。
  H-D（深跌撿便宜，描述性）：上市後 504 個交易日內，第一次出現「還原收盤價比上市以來最高還原收盤價低 50% 以上」的那天為觸發日。
      下一個交易日開盤買進，抱 63、126、252 個交易日。主樣本的每檔股票最多一次。另報觸發比例。

七、推論
  事件扎堆在熱市（尤其 2020–2021）。同一個月的事件彼此高度相關，不能當獨立樣本。
  主要做法：以事件日所在的「日曆月」為一個觀察值
  （H-A 用第 0 日的月份、H-B 與 H-C 用 U 的月份、H-D 用觸發日的月份）。
  月內異常報酬先取平均，再對各月取平均與 t 值（t＝平均 ÷（月間標準差 ÷ √月數））。每個月權重相同。
  同一格另外列出（都是同一格的不同描述，不另算成獨立檢定，但會計數）：
    逐事件的天真平均與 t 值（標示為「高估」）；逐事件中位數；逐事件 1%／99% 縮尾後的按月平均；
    Newey–West 修正的 t 值（持有期超過一個月時相鄰月份的視窗重疊；落後期數＝持有交易日 ÷ 21 取整後減 1）。
  門檻判定只用「按月平均與它的 t 值」。若縮尾版或 Newey–West 版與它明顯不同，照實寫出。
  前半與後半：把有事件的月份依時間排序，前一半（月數為奇數時多一個月）與後一半。

八、穩健性（固定）
  下列每一項都重做 14 格主表（H-A 四格、H-B 三格、H-C 四格、H-D 三格，對 5 檔老股）：
    只用「確認為 IPO」子樣本；只用「首日爆量」子樣本；排除 2020 與 2021 上市年度；
    事件月份前半；事件月份後半；排除視窗內下市的事件。
  主樣本 14 格另對 IWO、對 QQQ 各做一次。排除 2020–2021 的 H-C 63 日另對 IWO 做一格。
  假設閉鎖期 90 天：H-B 三格、H-B 成交量一格、H-C 63 日一格（重新配對）。
  進場改成 U+21 開盤：H-C 四個持有期。
  描述用（不檢定、另外計數）：H-C 63 日異常報酬按 U 的年份逐年列出。

九、日曆時間投資組合（H-C 主要規格）
  每個事件在 U+6 開盤買進，抱 63 個交易日，在第 63 個交易日收盤賣出。
  目標權重：每檔＝min(1 ÷ 持有檔數, 10%)；剩下的放 QQQ。
  只有在名單變動時才調回目標權重（進場在開盤調、出場在收盤調），其餘時間讓權重自己漂。
  成本：每一筆買或賣的金額各收 10 個基點（0.10%），QQQ 那一邊的買賣也收。
  持有中下市的股票以最後一筆價格凍結到預定出場日。
  期間：第一個進場日到 2025-12-31。期末還沒到期的部位以最後收盤價計。
  報告：年化報酬（CAGR）、最大回撤（用每日收盤）、年周轉率（單邊：買賣總額 ÷ 2 ÷ 平均淨值 ÷ 年數）、
        平均持有檔數、平均個股權重合計。
  比較：同一期間 100% QQQ（買進持有、不計成本）；同一套進出場時間表但把每檔事件股換成它的 5 檔對照股籃子（同樣收成本）。

十、事前設定的過關門檻（H-C 主要規格：U+6 開盤、63 日、主樣本、對 5 檔老股；五條全過才算過，少一條就是「未過門檻」）
  (1) 按月平均的 63 日異常報酬 ≥ +3 個百分點，而且 t ≥ 3.0。
  (2) 事件月份前半與後半都為正，而且各自 t ≥ 1.5。
  (3) 排除 2020–2021 上市年度後仍為正。
  (4) 對 IWO 也為正（對老股為正已含在第 1 條）。
  (5) 日曆時間投資組合扣成本後的 CAGR 高於同期間 100% QQQ。
  H-B 的判定：直接寫出 [U−10, U+5] 是否為負而且 |t| 超過運氣線，以及其中多少落在 U 之前、多少落在 U 之後。
  即使 H-C 五條全過，也只是「提名去做前瞻測試」。

十一、統計量計數與運氣線
  一格＝一個（假說 × 視窗 × 對照組 × 樣本或子樣本）的按月平均與 t 值。程式每算一格登記一次。
  事前登記的格數預計約 170 格（14 格主表 × 7 種樣本、對 IWO 與 QQQ 28 格、成交量 2 格、分組 32 格、
  90 天 5 格、U+21 進場 4 格、排除 2020–2021 對 IWO 1 格），實際以程式登記數為準。
  同格的伴隨數字、描述用的逐日與逐年表、投資組合的數字各自另外計數。
  運氣線：把事前登記的格數 N 代入 Bonferroni（雙尾 5% ÷ N）得到的 |t|，
  以及 N 個獨立檢定下「最大 |t|」的期望值，兩者都印出。同時印出各假說的獨立月數。

十二、與委託規格不同之處（全部在看任何價格與報酬之前決定）
  1. 新增手足規則 F6（規格只說移除單位、權證、權利的代號本身）。
  2. ipo_date 規則改成雙向（規格只說 ipo_date 早於第一個價格日 30 天以上）。
  3. 新增假起始日規則 F9、非普通股名稱 F4、重複 F3、代號形式 F2 的細節（保留 _OLD 與第五碼 Q／F／Y）。
  4. 價格行為篩選多一條 (b)「不論價位、每日波動中位數 ≤ 0.35%」；(a) 的「全部落在區間內」放寬為九成。
  5. 新增壞點過濾；每格加列中位數、縮尾平均、Newey–West t 值（門檻判定仍用規格指定的按月 t 值）。
  6. 新增「首日爆量」穩健性子樣本、成交量 [U+6, U+45] 一格、兩張描述用的表。
  7. 成交金額三等分改在 U 的日曆年內分；自身報酬三等分照規格全體一起分。
  8. H-A 的事件股規模量度用第 20 到 120 日（上市當天沒有歷史可用）。
  9. 「抱 N 個交易日」定義為第 N 個交易日收盤賣出（進場日算第 1 天）。
  10. 「Capital Corp」不單獨當成 SPAC 名稱，後面接編號才算。

十三、已知限制（結果怎麼讀）
  到期日是假設的，真實效果被稀釋。沒有承銷價，所以 H-A 是「首日收盤買進」而不是「抽中承銷價」的報酬。
  F11 用到上市後第 20 到 120 日的成交金額，H-A 因此帶有一點事後條件（上市後迅速沒量的股票被排除）。
  資料商名稱是現在的名稱，SPAC 篩選一定有漏網與誤殺，人工抽查會給出估計。
  下市用最後一筆價格，對破產的股票偏樂觀。
  沒有借券費、沒有買賣價差；成本只在投資組合裡收每邊 10 個基點，對剛上市的小型股可能偏低。
"""
# =================================================================================================
# 以上 docstring 就是事前登記，與 data/ipo_lockup_event_study_2026-12-04/prereg_frozen.txt 逐字相同。
# 登記後的更動紀錄與首跑結論寫在本檔最下方的 POST_REGISTRATION_LOG（docstring 之外，雜湊不受影響）。
#
# Run:
#   1) 系統 python3（有 yfinance）先抓 IWO：  python3 tools/backtests/ipo_lockup_event_study_2026-12-04.py --fetch-etf
#   2) 借用 fadacai-ranker 的環境（有 pyarrow；唯讀、不安裝任何東西）跑主程式：
#        ../fadacai-ranker/.venv/bin/python tools/backtests/ipo_lockup_event_study_2026-12-04.py
#   資料庫位置預設為本專案旁邊的 fadacai-ranker 資料夾，可用環境變數 FADACAI_RANKER_DIR 覆寫。
#   IPO_CACHE_DIR（選用）：指定一個暫存資料夾，存放整理好的價格矩陣（約 2 GB），重跑比較快。
#   --as-registered：跳過「登記後更動 2」的資料修正，重現完全照登記的版本（輸出檔名加 _as_registered）。先跑這個再跑主程式。
#   --sample-only：只做樣本建構與人工抽查名單，不算任何報酬。
# Output: tools/backtests/data/ipo_lockup_event_study_2026-12-04/（summary.txt、verdict.json、各 csv）
#
# 首跑結論（2026-12-04；寫在 docstring 之外，事前登記的文字與雜湊不動）：H-C 未過門檻。
#   主要規格（到期後第 6 日開盤買進、抱 63 日、對 5 檔同規模老股）：按月平均 +2.03 個百分點、t = +1.33
#   （1,396 個事件、178 個月；門檻是 +3 個百分點且 t ≥ 3.0）。前半 −1.04（t −0.88）、後半 +5.10（t +1.84）。
#   排除 2020–2021 上市仍為正（+3.35）、對 IWO 為正（+1.77），這兩條過；投資組合年化 16.83% 輸 QQQ 的 19.40%。
#   「完全照登記、不做資料修正」的版本：+1.89、t = +1.20，同樣未過。
#   H-B：到期前十個交易日 −1.23%（t −2.79），到期日起六日 +0.09%；合計 −1.23%（t −2.13），為負但未超過運氣線 3.62。
#        成交量在到期日後六天比對照股高 23%（t 7.5），假設的到期日有對到。
#   H-C 分組：跌最多的一組 −0.93%，漲最多的一組 +6.59%；撿便宜的方向是反的。
#   H-D：跌一半再買，抱 63 日對老股 −5.03%（t −2.66），對 QQQ −6.63%（t −3.34）。
#   H-A：主樣本 63 日 +10.81%（t 4.43），但主樣本用到上市後第 20–120 日的成交金額，上市當天做不到；
#        換成當天就知道的門檻（事後探索）只剩 +2.06%（對 IWO），抱一年輸 QQQ 7.57 個百分點。
#   人工抽查：主樣本 20 檔有 8 檔不是真正的新股（分拆、轉板、重整後掛牌等）；被移除的 20 檔有 3 檔誤殺。
#   共 170 格事前登記的統計量、22 格事後探索。寫作：research/ipo-lockup-event-study-2026-12-04.md
# =================================================================================================
import hashlib
import json
import math
import os
import re
import sys
import time
import warnings
from statistics import NormalDist

warnings.filterwarnings("ignore")
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
TAG = "ipo_lockup_event_study_2026-12-04"
OUT_DIR = os.path.join(HERE, "data", TAG)
RANKER = os.environ.get("FADACAI_RANKER_DIR", os.path.normpath(os.path.join(HERE, "..", "..", "..", "fadacai-ranker")))
SILVER = os.path.join(RANKER, "data", "silver")
PX = os.path.join(SILVER, "prices_adjusted", "prices.parquet")
MASTER = os.path.join(SILVER, "security_master", "securities.parquet")
GENERAL = os.path.join(SILVER, "eodhd_fundamentals_general", "general.parquet")
BENCH = os.path.join(SILVER, "benchmark_prices", "prices.parquet")
ETF_CSV = os.path.join(OUT_DIR, "etf_iwo_qqq_yfinance.csv")
CACHE_DIR = os.environ.get("IPO_CACHE_DIR", "")
END = "2025-12-31"
SEED = 20261204
EXCH = ["NYSE", "NASDAQ", "NYSE MKT", "AMEX"]

# ---- 事前登記的常數（對應 docstring 第四節）-------------------------------------------------------
SUFFIX_RE = re.compile(r"(_OLD(OLD)*\d*|\d+)$")
FORM_OK_RE = re.compile(r"^([A-Z]{1,4}|[A-Z]{4}[QFY])$")
CTRL_FORM_RE = re.compile(r"^[A-Z]{1,4}$")
F4_RE = re.compile(
    r"\bfunds?\b|\betf\b|\betn\b|term trust|municipal|income trust|closed|income portfolio|allocation trust"
    r"|opportunit\w* trust|dividend trust|high yield trust|sciences? (and technology )?trust|technology trust"
    r"|innovation (&|and) growth trust|investment trust$|infrastructure trust|value trust|go anywhere trust"
    r"|participation trust|managers trust|covington trust|tidal trust|physical \w+ trust|series \d{4}"
    r"|\bnotes?\b|\bnts?\b|debenture|preferred|\bpfd\b|\bpr$|warrant|corp units?|equity units?|\brights?\b"
    r"|\d\s?%|when.issued|ex-distribution|\btest\b|\bcvr\b|144a|\bgdr\b|\belks\b|\bctf\b"
)
_ROMAN = r"(i|ii|iii|iv|v|vi|vii|viii|ix|x|xi|xii)"
F5_RE = re.compile(
    r"acqui|blank\s*check|\bspac\b|merger\s+(corp|co\b|sub|partners)|special\s+purpose"
    r"|capital\s+corp(oration)?\.?,?\s+(i|ii|iii|iv|v|vi|vii|viii|ix|x|\d)\b"
    r"|growth opportunit|(opportunit\w*|transition|impact)\s+(corp|corporation|co|ltd|limited|inc)\b"
    r"|(?<![.\w])" + _ROMAN + r"\.?,?(\s+(inc|corp|corporation|co|ltd|limited|company)\.?)?"
    r"(\s+class [a-z]\b.*|\s+ordinary shares?.*|\s+common stock.*)?$"
)
F6_WINDOW = (-400, 1100)      # 手足的第一個價格日相對本股第一個價格日（日曆天）
F7_DAYS, F7_MIN = 60, 30
F7A_LO, F7A_HI, F7A_SHARE, F7A_VOL = 9.50, 10.70, 0.90, 0.006
F7B_VOL = 0.0035
F8_DAYS = 30
F9_N = 15
F9_DATES = {"2014-07-14", "2015-01-02"}
F10_PX = 5.0
F11_LO, F11_HI, F11_MIN, F11_DV = 20, 120, 40, 2_000_000.0
CONF_DAYS = 5
VOLSIG_X = 3.0
LOCK_DAYS, LOCK_DAYS_ALT = 180, 90
SEASONED, CTRL_PX, CTRL_WIN, CTRL_MIN, N_CTRL = 756, 5.0, 60, 40, 5
HA_H = [21, 63, 126, 252]
HC_H = [63, 21, 126, 252]
HD_H = [63, 126, 252]
HD_LOOK, HD_DD = 504, 0.50
COST = 0.0010
CAP = 0.10

LINES = []
COUNT = {"prereg_cells": 0, "prereg_companions": 0, "prereg_descriptive": 0, "prereg_portfolio": 0,
         "posthoc_cells": 0, "posthoc_other": 0}
ROWS = []


def p(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    LINES.append(s)


# -------------------------------------------------------------------------------------------------
# ETF 下載（系統 python3 執行；只有這個函式用到 yfinance）
# -------------------------------------------------------------------------------------------------
def fetch_etf():
    import yfinance as yf
    os.makedirs(OUT_DIR, exist_ok=True)
    frames = []
    for tk in ["IWO", "QQQ"]:
        d = yf.download(tk, start="2009-06-01", end="2026-01-01", auto_adjust=False, progress=False)
        if isinstance(d.columns, pd.MultiIndex):
            d.columns = [c[0] for c in d.columns]
        d = d.reset_index()[["Date", "Open", "Close", "Adj Close", "Volume"]]
        d["Date"] = pd.to_datetime(d["Date"]).dt.strftime("%Y-%m-%d")
        d = d[d["Date"] <= END]
        d.insert(0, "symbol", tk)
        frames.append(d)
    out = pd.concat(frames, ignore_index=True)
    out.columns = ["symbol", "date", "open", "close", "adjusted_close", "volume"]
    out.to_csv(ETF_CSV, index=False)
    print("saved", ETF_CSV, len(out), out.groupby("symbol").date.agg(["min", "max", "count"]).to_string())


# -------------------------------------------------------------------------------------------------
# 讀資料、整理成（交易日 × 代號）矩陣
# -------------------------------------------------------------------------------------------------
def strip_suffix(sym):
    return SUFFIX_RE.sub("", sym)


def ffill_index(valid):
    """回傳每格「最近一個有效列」的列號（之前沒有有效值則為 -1）。"""
    T = valid.shape[0]
    idx = np.where(valid, np.arange(T, dtype=np.int32)[:, None], -1).astype(np.int32)
    np.maximum.accumulate(idx, axis=0, out=idx)
    return idx


def bfill_index(valid):
    T = valid.shape[0]
    idx = np.where(valid, np.arange(T, dtype=np.int32)[:, None], T).astype(np.int32)
    idx = idx[::-1]
    np.minimum.accumulate(idx, axis=0, out=idx)
    return idx[::-1]


def load_matrices(univ, cal):
    """univ：要建欄位的代號清單；cal：交易日字串清單。回傳 AC（還原收盤）、AO（還原開盤）、C（原始收盤）、V（股數）。"""
    key = hashlib.sha256(("|".join(univ) + "#" + "|".join(cal)).encode()).hexdigest()[:16]
    if CACHE_DIR:
        f = os.path.join(CACHE_DIR, f"ipo_mats_{key}.npz")
        if os.path.exists(f):
            z = np.load(f)
            return z["AC"], z["AO"], z["C"], z["V"], dict(json.loads(str(z["info"])))
    import pyarrow.parquet as pq
    t0 = time.time()
    sym_index = pd.Index(univ)
    cal_index = pd.Index(cal)
    T, N = len(cal), len(univ)
    AC = np.full((T, N), np.nan, dtype=np.float64)
    AO = np.full((T, N), np.nan, dtype=np.float64)
    C = np.full((T, N), np.nan, dtype=np.float32)
    V = np.full((T, N), np.nan, dtype=np.float32)
    info = {"rows_univ": 0, "rows_off_calendar": 0, "rows_invalid": 0}
    pf = pq.ParquetFile(PX, read_dictionary=["date", "symbol"])
    for rg in range(pf.num_row_groups):
        df = pf.read_row_group(rg, columns=["date", "symbol", "open", "close", "adjusted_close", "volume"]).to_pandas()
        sc, dc = df["symbol"].cat, df["date"].cat
        j = sym_index.get_indexer(sc.categories)[sc.codes.values]
        i = cal_index.get_indexer(dc.categories)[dc.codes.values]
        inu = j >= 0
        info["rows_univ"] += int(inu.sum())
        info["rows_off_calendar"] += int((inu & (i < 0)).sum())
        cl = df["close"].values
        ad = df["adjusted_close"].values
        op = df["open"].values
        vo = df["volume"].values.astype(np.float64)
        good = (cl > 0) & (ad > 0) & (cl < 999_999) & (ad < 999_999)
        info["rows_invalid"] += int((inu & (i >= 0) & ~good).sum())
        ok = inu & (i >= 0) & good
        ii, jj = i[ok], j[ok]
        AC[ii, jj] = ad[ok]
        C[ii, jj] = cl[ok]
        V[ii, jj] = vo[ok]
        o = op[ok]
        ao = np.where((o > 0) & (o < 999_999), o * ad[ok] / cl[ok], np.nan)
        AO[ii, jj] = ao
    info["load_seconds"] = round(time.time() - t0, 1)
    if CACHE_DIR:
        os.makedirs(CACHE_DIR, exist_ok=True)
        np.savez(os.path.join(CACHE_DIR, f"ipo_mats_{key}.npz"), AC=AC, AO=AO, C=C, V=V, info=json.dumps(info))
    return AC, AO, C, V, info


# -------------------------------------------------------------------------------------------------
# 統計
# -------------------------------------------------------------------------------------------------
def month_stats(months, x):
    """按月平均 → 月數、平均、t。months：字串陣列；x：浮點陣列（不可有缺值）。"""
    if len(x) == 0:
        return 0, np.nan, np.nan, None
    s = pd.Series(x, index=months).groupby(level=0).mean().sort_index()
    m = len(s)
    mu = s.mean()
    sd = s.std(ddof=1) if m > 1 else np.nan
    t = mu / (sd / math.sqrt(m)) if m > 1 and sd > 0 else np.nan
    return m, mu, t, s


def nw_t(s, lag):
    """Newey–West（Bartlett 核）修正的 t；s：按月平均的時間序列。"""
    x = s.values.astype(float)
    m = len(x)
    if m < 3:
        return np.nan
    mu = x.mean()
    e = x - mu
    var = (e * e).sum() / m
    for l in range(1, min(lag, m - 1) + 1):
        g = (e[l:] * e[:-l]).sum() / m
        var += 2 * (1 - l / (lag + 1)) * g
    if var <= 0:
        return np.nan
    return mu / math.sqrt(var / m)


def cell(hyp, window, control, sample, months, ar, lag=0, kind="prereg", raw_stock=None, raw_ctrl=None, note=""):
    """登記一格：按月平均與 t（判定用），外加同格的伴隨數字。"""
    months = np.asarray(months)
    ar = np.asarray(ar, dtype=float)
    ok = np.isfinite(ar)
    months, ar = months[ok], ar[ok]
    n = len(ar)
    m, mu, t, s = month_stats(months, ar)
    row = {"kind": kind, "hyp": hyp, "window": window, "control": control, "sample": sample,
           "n_events": n, "n_months": m, "mean_month": mu, "t_month": t}
    if n > 1:
        row["t_nw"] = nw_t(s, lag) if lag > 0 else t
        row["naive_mean"] = ar.mean()
        sd = ar.std(ddof=1)
        row["naive_t"] = ar.mean() / (sd / math.sqrt(n)) if sd > 0 else np.nan
        row["median"] = float(np.median(ar))
        lo, hi = np.percentile(ar, [1, 99])
        _, wmu, wt, _ = month_stats(months, np.clip(ar, lo, hi))
        row["wins_mean_month"], row["wins_t_month"] = wmu, wt
        row["pct_positive"] = float((ar > 0).mean())
    if raw_stock is not None:
        rs = np.asarray(raw_stock, dtype=float)[ok]
        row["raw_stock_mean"] = float(np.nanmean(rs)) if n else np.nan
    if raw_ctrl is not None:
        rc = np.asarray(raw_ctrl, dtype=float)[ok]
        row["raw_ctrl_mean"] = float(np.nanmean(rc)) if n else np.nan
    row["note"] = note
    ROWS.append(row)
    if kind == "prereg":
        COUNT["prereg_cells"] += 1
        COUNT["prereg_companions"] += 5
    else:
        COUNT["posthoc_cells"] += 1
    return row


def diff_cell(hyp, window, control, sample, months_a, ar_a, months_b, ar_b, lag=0, kind="prereg"):
    """兩組的差（同月都有事件的月份才算）。"""
    oa, ob = np.isfinite(ar_a), np.isfinite(ar_b)
    sa = pd.Series(np.asarray(ar_a)[oa], index=np.asarray(months_a)[oa]).groupby(level=0).mean()
    sb = pd.Series(np.asarray(ar_b)[ob], index=np.asarray(months_b)[ob]).groupby(level=0).mean()
    d = (sa - sb).dropna().sort_index()
    m = len(d)
    mu = d.mean() if m else np.nan
    sd = d.std(ddof=1) if m > 1 else np.nan
    t = mu / (sd / math.sqrt(m)) if m > 1 and sd > 0 else np.nan
    row = {"kind": kind, "hyp": hyp, "window": window, "control": control, "sample": sample,
           "n_events": int(oa.sum() + ob.sum()), "n_months": m, "mean_month": mu, "t_month": t,
           "t_nw": nw_t(d, lag) if (lag > 0 and m > 2) else t, "note": "同月兩組都有事件的月份之差"}
    ROWS.append(row)
    if kind == "prereg":
        COUNT["prereg_cells"] += 1
    else:
        COUNT["posthoc_cells"] += 1
    return row


def luck_lines(n):
    nd = NormalDist()
    bonf = nd.inv_cdf(1 - 0.025 / n)
    xs = np.linspace(0, 8, 16001)
    cdf = np.array([2 * nd.cdf(x) - 1 for x in xs])
    emax = float(((1 - cdf ** n)[:-1] + (1 - cdf ** n)[1:]).sum() * (xs[1] - xs[0]) / 2)
    return bonf, emax


def fmt_pct(x, d=2):
    return "  n/a " if x is None or not np.isfinite(x) else f"{x * 100:+.{d}f}%"


def fmt_t(x):
    return " n/a" if x is None or not np.isfinite(x) else f"{x:+.2f}"


# -------------------------------------------------------------------------------------------------
# 主程式
# -------------------------------------------------------------------------------------------------
def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    t_start = time.time()
    doc_hash = hashlib.sha256(__doc__.encode("utf-8")).hexdigest()
    frozen_hash = open(os.path.join(OUT_DIR, "prereg_sha256.txt")).read().split()[0]
    p("=" * 100)
    p("新股上市後、閉鎖期到期前後、到期後撿便宜：事前登記的事件研究（2026-12-04）")
    p(f"事前登記 docstring sha256 = {doc_hash}")
    p(f"首跑前凍結的 sha256       = {frozen_hash}  →  {'一致' if doc_hash == frozen_hash else '不一致！！'}")
    p("=" * 100)

    # ---- 交易日曆與 ETF ---------------------------------------------------------------------------
    bench = pd.read_parquet(BENCH)
    q = bench[(bench.symbol == "QQQ") & (bench.date <= END)].sort_values("date")
    cal = q.date.tolist()
    T = len(cal)
    cal_dt = pd.to_datetime(cal).values
    cal_month = np.array([d[:7] for d in cal])
    Q_ac = q.adjusted_close.values.astype(float)
    Q_ao = (q.open.values * q.adjusted_close.values / q.close.values).astype(float)
    etf = pd.read_csv(ETF_CSV)
    assert etf.date.max() <= END
    iwo = etf[etf.symbol == "IWO"].set_index("date").reindex(cal)
    I_ac = iwo.adjusted_close.ffill().values.astype(float)
    I_ao = (iwo.open * iwo.adjusted_close / iwo.close).values.astype(float)
    I_ao = np.where(np.isfinite(I_ao), I_ao, I_ac)
    yq = etf[etf.symbol == "QQQ"].set_index("date").reindex(cal).adjusted_close
    both = pd.DataFrame({"e": Q_ac, "y": yq.values}, index=cal).dropna()
    rr = both.pct_change().dropna()
    p(f"交易日曆：{cal[0]} → {cal[-1]}，共 {T} 個交易日。IWO 有效日 {int(np.isfinite(iwo.adjusted_close.values).sum())}"
      f"（自 {iwo.adjusted_close.first_valid_index()}）。")
    p(f"QQQ 交叉檢查（資料庫 對 yfinance，{len(rr)} 日）：日報酬相關 {rr.e.corr(rr.y):.5f}，最大絕對差 {abs(rr.e - rr.y).max():.4f}。")

    # ---- 主檔 -------------------------------------------------------------------------------------
    import pyarrow.parquet as pq
    sm = pd.read_parquet(MASTER)
    assert sm.symbol.is_unique
    gen = pd.read_parquet(GENERAL)[["symbol", "ipo_date"]].drop_duplicates("symbol")
    agg = pq.read_table(PX, columns=["date", "symbol"]).group_by("symbol").aggregate(
        [("date", "min"), ("date", "max"), ("date", "count")]).to_pandas()
    agg = agg.rename(columns={"date_min": "raw_first", "date_max": "raw_last", "date_count": "raw_n"})
    sm = sm.merge(agg, on="symbol", how="left").merge(gen, on="symbol", how="left")
    sm["name"] = sm["name"].fillna("").astype(str)
    sm["base"] = sm.symbol.map(strip_suffix)
    maj = sm[sm.exchange.isin(EXCH)].copy()
    maj["form_ok"] = maj.base.map(lambda b: bool(FORM_OK_RE.match(b)))
    univ = sorted(maj[maj.form_ok & maj.raw_first.notna()].symbol.tolist())
    N = len(univ)
    p(f"主檔：四個交易所共 {len(maj)} 個代號，其中 {int(maj.raw_first.notna().sum())} 個有價格；代號形式合格且有價格的 {N} 個（建矩陣）。")

    AC, AO, C, V, info = load_matrices(univ, cal)
    p(f"價格讀取：{info}")
    cols_all = np.arange(N)[None, :]

    # ---- 登記後更動 1（在算任何報酬之前）：第 0 日必須是「有成交」的第一天 ------------------------
    # 資料商在許多新股掛牌前 1–3 天放了一列「收盤＝承銷價、成交量＝0」的佔位資料。那不是交易日。
    # 做法：每個代號第一個「成交股數 > 0」的有效日之前的資料列全部視為缺值（事件股與對照股一律同樣處理）。
    valid = np.isfinite(AC)
    traded = valid & (V > 0)
    has_tr = traded.any(axis=0)
    ft = np.where(has_tr, traded.argmax(axis=0), T)
    fv = np.where(valid.any(axis=0), valid.argmax(axis=0), T)
    lead = np.arange(T)[:, None] < ft[None, :]
    n_lead_rows = int((valid & lead).sum())
    lead_cols = (ft > fv)
    raw_first_valid_idx = fv.copy()
    for M_ in (AC, AO, C, V):
        M_[lead] = np.nan
    del traded, lead
    p(f"第 0 日修正：{int(lead_cols.sum())} 個代號在第一個有成交的日子之前有零成交量的資料列（共 {n_lead_rows} 列），已視為缺值。")

    # ---- 壞點過濾 ---------------------------------------------------------------------------------
    valid = np.isfinite(AC)
    lv = ffill_index(valid)
    nv = bfill_index(valid)
    prev_idx = np.vstack([np.full((1, N), -1, np.int32), lv[:-1]])
    next_idx = np.vstack([nv[1:], np.full((1, N), T, np.int32)])
    prev = AC[np.clip(prev_idx, 0, T - 1), cols_all]
    prev[prev_idx < 0] = np.nan
    nxt = AC[np.clip(next_idx, 0, T - 1), cols_all]
    nxt[next_idx >= T] = np.nan
    bad = valid & (((AC >= 5 * prev) & (AC >= 5 * nxt)) | ((AC <= prev / 5) & (AC <= nxt / 5)))
    n_bad = int(bad.sum())
    del prev, nxt, prev_idx, next_idx, nv
    AC[bad] = np.nan
    AO[bad] = np.nan
    C[bad] = np.nan
    V[bad] = np.nan
    valid = np.isfinite(AC)
    lv = ffill_index(valid)

    # ---- 登記後更動 2（看到首跑結果之後；資料錯誤修正，不是調參數）----------------------------------
    # 首跑出現不可能的數字（對照組 6 天平均 +3,212%、H-D 個股平均 +1,330%），追查後是價格表的三種缺陷：
    #   甲、還原因子突然跳動而原始收盤價連續（資料商把同一次併股調整了兩次）；
    #   乙、原始價格在不同時段用不同的分割單位，或同一代號混入別的交易所的另一檔證券（價格相差數倍到數萬倍）；
    #   丙、清算式配息沒有還原。
    # 修正 (a)：某日「還原因子」相對前一有效日變動 3 倍以上、原始收盤價比值在 (0.4, 2.5) 之內、
    #           而還原收盤價比值超出 [1/3, 3]，該日報酬改用原始收盤價的比值（全部代號）。
    # 修正 (b)：(a) 之後，日對日還原收盤價比值 ≥ 5 或 ≤ 1/5 稱為「斷點」。
    #           對照股只要在 [配對日−60, 配對日+290] 內有斷點，就不能當該事件的對照股。
    # 修正 (c)：事件股在第 0 日後 760 個交易日內的斷點，同時符合下列三條才當成真實漲跌保留，否則該日報酬視為零：
    #           比值在 (1/20, 20) 之內；前後 20 個交易日內沒有反方向的斷點；
    #           當日成交金額 ≥ 之前 20 個有效日成交金額中位數的 5 倍（真實的暴漲暴跌一定爆量）。
    # 加上 --as-registered 會跳過這三項，重現「完全照登記」的版本，兩個版本都報告。
    REPAIR = "--as-registered" not in sys.argv
    SFX = "" if REPAIR else "_as_registered"
    prev_idx = np.vstack([np.full((1, N), -1, np.int32), lv[:-1]])
    pa = AC[np.clip(prev_idx, 0, T - 1), cols_all]
    pa[prev_idx < 0] = np.nan
    r_adj = (AC / pa).astype(np.float32)
    pcl = C[np.clip(prev_idx, 0, T - 1), cols_all]
    pcl[prev_idx < 0] = np.nan
    r_raw = (C / pcl).astype(np.float32)
    del pa, pcl, prev_idx
    n_fix_a = 0
    brk = np.zeros((T, N), dtype=bool)
    if REPAIR:
        with np.errstate(all="ignore"):
            f_ratio = r_adj / r_raw
            fix_a = valid & ((f_ratio >= 3) | (f_ratio <= 1 / 3)) & (r_raw > 0.4) & (r_raw < 2.5) & ((r_adj > 3) | (r_adj < 1 / 3))
        ta, ca = np.where(fix_a)
        for t_, c_ in zip(ta, ca):
            sc = float(r_raw[t_, c_]) / float(r_adj[t_, c_])
            AC[t_:, c_] *= sc
            AO[t_:, c_] *= sc
            r_adj[t_, c_] = r_raw[t_, c_]
        n_fix_a = len(ta)
        del f_ratio, fix_a
        with np.errstate(all="ignore"):
            brk = valid & ((r_adj >= 5) | (r_adj <= 0.2))
        p(f"登記後更動 2：(a) 修正 {n_fix_a} 個還原因子跳動點（{len(set(ca))} 個代號）；"
          f"(b) 修正後仍有 {int(brk.sum())} 個斷點，分布在 {int(brk.any(axis=0).sum())} 個代號（共 {N} 個）。")
    else:
        p("【本次以 --as-registered 執行：不做登記後更動 2 的資料修正】")
    cbrk = np.cumsum(brk, axis=0, dtype=np.int32)
    Pc = AC[np.clip(lv, 0, T - 1), cols_all]
    Pc[lv < 0] = np.nan
    has = valid.any(axis=0)
    first_idx = np.where(has, valid.argmax(axis=0), T + 10_000)
    last_idx = np.where(has, T - 1 - valid[::-1].argmax(axis=0), -1)
    n_valid = valid.sum(axis=0)
    DV = C * V
    p(f"壞點過濾：移除 {n_bad} 個「一天尖刺」的資料點（全部代號、全部年份）。")

    u = pd.DataFrame({"symbol": univ}).merge(maj[["symbol", "name", "exchange", "base", "ipo_date", "is_delisted"]],
                                             on="symbol", how="left")
    u["col"] = np.arange(N)
    u["first_idx"] = first_idx
    u["last_idx"] = last_idx
    u["n_valid"] = n_valid
    u["first_date"] = [cal[i] if i < T else None for i in first_idx]
    u["last_date"] = [cal[i] if i >= 0 else None for i in last_idx]
    u["lname"] = u.name.str.lower().str.strip()
    u["grp"] = (u.exchange == "NASDAQ").astype(int)
    u["lead_zero_rows"] = np.where(lead_cols, ft - raw_first_valid_idx, 0)

    # ---- 樣本建構 F1–F11 ---------------------------------------------------------------------------
    LO, HI = "2010-01-01", "2025-06-30"
    majc = maj.merge(u[["symbol", "first_date"]], on="symbol", how="left")
    majc["f1_date"] = majc.first_date.where(majc.form_ok & majc.first_date.notna(), majc.raw_first)
    f1 = majc[(majc.f1_date >= LO) & (majc.f1_date <= HI)].copy()
    f1["year"] = f1.f1_date.str[:4]
    stage = pd.DataFrame({"F1 新上市候選": f1.groupby("year").size()})
    stage["F2 代號形式不合 移除"] = f1[~f1.form_ok].groupby("year").size()

    c = u[(u.first_date >= LO) & (u.first_date <= HI)].copy()
    c["year"] = c.first_date.str[:4]
    stage["F2b 從未有成交量 移除"] = f1[f1.form_ok & ~f1.symbol.isin(c.symbol)].groupby("year").size()
    # F3 重複
    named = (c.lname != "") & (c.lname != c.symbol.str.lower()) & (c.lname != c.base.str.lower())
    c["dupkey"] = np.where(named, c.lname + "|" + c.first_date, c.symbol + "|uniq")
    c = c.sort_values(["dupkey", "n_valid", "symbol"], ascending=[True, False, True])
    c["f3_dup"] = c.duplicated("dupkey", keep="first")
    c = c.sort_values("symbol").reset_index(drop=True)
    # F4 / F5 名稱
    c["f4"] = c.lname.map(lambda s: bool(F4_RE.search(s)))
    c["f5"] = c.lname.map(lambda s: bool(F5_RE.search(s)))
    # F6 手足
    sib = sm.dropna(subset=["raw_first"]).groupby("base").raw_first.apply(list).to_dict()

    def has_sibling(base, first_date):
        b4 = base[:4] if len(base) == 5 else base
        names = [b4 + s for s in ("-U", "-UN", "-WS", "-WT", "-W", "-R", "-RI", "-RT")]
        if len(b4) == 4:
            names += [b4 + s for s in ("U", "W", "R")]
        d0 = pd.Timestamp(first_date)
        for nm in names:
            for fd in sib.get(nm, []):
                gap = (pd.Timestamp(fd) - d0).days
                if F6_WINDOW[0] <= gap <= F6_WINDOW[1]:
                    return nm
        return ""

    c["f6_sib"] = [has_sibling(b, d) for b, d in zip(c.base, c.first_date)]
    c["f6"] = c.f6_sib != ""
    # F7 價格行為
    f7, f7_share, f7_med, first_close, dvmed, dvn, v0ratio = [], [], [], [], [], [], []
    for col, fi in zip(c.col.values, c.first_idx.values):
        seg = C[fi:fi + F7_DAYS, col]
        vv = seg[np.isfinite(seg)].astype(float)
        if len(vv) >= F7_MIN:
            med = float(np.median(np.abs(np.diff(vv) / vv[:-1])))
            share = float(((vv >= F7A_LO) & (vv <= F7A_HI)).mean())
            flag = (share >= F7A_SHARE and med <= F7A_VOL) or (med <= F7B_VOL)
        else:
            med, share, flag = np.nan, np.nan, False
        f7.append(flag)
        f7_share.append(share)
        f7_med.append(med)
        first_close.append(float(C[fi, col]))
        w = DV[fi + F11_LO:fi + F11_HI + 1, col]
        k = int(np.isfinite(w).sum())
        dvn.append(k)
        dvmed.append(float(np.nanmedian(w)) if k > 0 else np.nan)
        vw = V[fi + F11_LO:fi + F11_HI + 1, col]
        vm = float(np.nanmedian(vw)) if k > 0 else np.nan
        v0ratio.append(float(V[fi, col]) / vm if (k > 0 and vm > 0) else np.nan)
    c["f7"], c["f7_share"], c["f7_med"] = f7, f7_share, f7_med
    c["first_close"], c["dv_med"], c["dv_n"], c["v0_ratio"] = first_close, dvmed, dvn, v0ratio
    # F8 ipo_date
    gap = (pd.to_datetime(c.first_date) - pd.to_datetime(c.ipo_date, errors="coerce")).dt.days
    c["ipo_gap"] = gap
    c["f8_before"] = gap > F8_DAYS
    c["f8_after"] = gap < -F8_DAYS
    c["f8"] = c.f8_before | c.f8_after
    c["confirmed"] = gap.abs() <= CONF_DAYS
    # F9 假起始日
    pre9 = c[~c.f3_dup & ~c.f4 & ~c.f5]
    vc = pre9.first_date.value_counts()
    bad_dates = set(vc[vc >= F9_N].index) | F9_DATES
    c["f9"] = c.first_date.isin(bad_dates)
    # F10 / F11
    c["f10"] = c.first_close < F10_PX
    c["f11_short"] = c.dv_n < F11_MIN
    c["f11_low"] = (~c.f11_short) & (c.dv_med < F11_DV)
    c["f11"] = c.f11_short | c.f11_low
    c["volsig"] = c.v0_ratio >= VOLSIG_X

    alive = pd.Series(True, index=c.index)
    order = [("F3 重複 移除", "f3_dup"), ("F4 非普通股名稱 移除", "f4"), ("F5 SPAC 名稱 移除", "f5"),
             ("F6 有單位/權證/權利手足 移除", "f6"), ("F7 價格行為像 SPAC 移除", "f7"),
             ("F8a ipo_date 早於首日30天以上 移除", "f8_before"), ("F8b ipo_date 晚於首日30天以上 移除", "f8_after"),
             ("F9 假起始日 移除", "f9"), ("F10 首日收盤<5美元 移除", "f10"),
             ("F11a 第20–120日有效日<40 移除", "f11_short"), ("F11b 成交金額中位數<200萬 移除", "f11_low")]
    c["removed_by"] = ""
    for label, flag in order:
        hit = alive & c[flag]
        stage[label] = c[hit].groupby("year").size()
        c.loc[hit, "removed_by"] = flag
        alive &= ~c[flag]
    c["main"] = alive
    stage["主樣本"] = c[c.main].groupby("year").size()
    stage["其中 確認為IPO"] = c[c.main & c.confirmed].groupby("year").size()
    stage["其中 首日爆量"] = c[c.main & c.volsig].groupby("year").size()
    stage = stage.fillna(0).astype(int)
    stage.loc["合計"] = stage.sum()
    stage.to_csv(os.path.join(OUT_DIR, "sample_filter_counts_by_year.csv"))
    p("\n【1】樣本建構：各上市年度、每一步移除的檔數（依序套用）")
    with pd.option_context("display.width", 300, "display.max_columns", 30):
        short = stage.copy()
        short.columns = ["F1候選", "F2形式", "F2b無量", "F3重複", "F4非普通", "F5SPAC名", "F6手足", "F7價格", "F8a早", "F8b晚", "F9假日",
                         "F10<5元", "F11a短", "F11b量小", "主樣本", "確認IPO", "首日爆量"]
        p(short.to_string())
    p(f"F9 判定為假起始日的日期：{sorted(bad_dates)}")
    spac_any = c[~c.f3_dup & c.year.isin(["2020", "2021"])]
    p(f"2020–2021 上市、代號形式合格且不重複的候選 {len(spac_any)} 檔；"
      f"其中被 F5（名稱）、F6（手足）、F7（價格行為）任一條判為 SPAC 的 {int((spac_any.f5 | spac_any.f6 | spac_any.f7).sum())} 檔"
      f"（F5 {int(spac_any.f5.sum())}、F6 {int(spac_any.f6.sum())}、F7 {int(spac_any.f7.sum())}，三條有重疊）；"
      f"依序套用時實際在這三步被移除的是 {int(spac_any.removed_by.isin(['f5', 'f6', 'f7']).sum())} 檔。")
    p("另：代號本身就是單位、權證、權利的，已在 F2 移除（見上表 F2 欄，2020–2021 兩年合計 "
      f"{int(stage.loc[['2020', '2021'], 'F2 代號形式不合 移除'].sum())} 個代號）。")

    S = c[c.main].sort_values("symbol").reset_index(drop=True)
    nS = len(S)
    p(f"主樣本 {nS} 檔；確認為 IPO {int(S.confirmed.sum())} 檔；首日爆量 {int(S.volsig.sum())} 檔；"
      f"其中資料顯示後來下市或停止報價（最後價格日早於 {cal[-1]}）{int((S.last_idx < T - 1).sum())} 檔。")
    p(f"主樣本中有 {int((S.lead_zero_rows > 0).sum())} 檔原本第一列是零成交量的佔位資料（多為承銷價）；"
      f"第 0 日已改成第一個有成交的日子（中位數往後 {S[S.lead_zero_rows > 0].lead_zero_rows.median():.0f} 個交易日）。")
    p(f"主樣本首日量比（第 0 日股數 ÷ 第 20–120 日中位數）中位數 {S.v0_ratio.median():.1f} 倍；"
      f"確認為 IPO 者中位數 {S[S.confirmed].v0_ratio.median():.1f} 倍；確認為 IPO 者達 3 倍的比例 {(S[S.confirmed].v0_ratio >= 3).mean():.1%}。")

    # 登記後更動 2 (c)：事件股的斷點逐一判定
    rep_rows = []
    if REPAIR:
        for col, d0, sym in zip(S.col.values, S.first_idx.values, S.symbol.values):
            hi_ = min(d0 + 760, T - 1)
            days = np.where(brk[d0 + 1:hi_ + 1, col])[0] + d0 + 1
            if len(days) == 0:
                continue
            allb = np.where(brk[:, col])[0]
            for t_ in days:
                rt = float(r_adj[t_, col])
                opp = [x for x in allb if x != t_ and abs(x - t_) <= 20 and ((r_adj[x, col] >= 5) != (rt >= 5))]
                w_ = DV[max(d0, t_ - 40):t_, col]
                w_ = w_[np.isfinite(w_)][-20:]
                med_ = float(np.median(w_)) if len(w_) else 0.0
                dv_t_ = float(DV[t_, col]) if np.isfinite(DV[t_, col]) else 0.0
                vol_ok = (dv_t_ >= 5 * med_) and dv_t_ > 0
                genuine = (1 / 20 < rt < 20) and (len(opp) == 0) and vol_ok
                rep_rows.append({"symbol": sym, "date": cal[t_], "day_from_listing": int(t_ - d0), "adj_ratio": rt,
                                 "dollar_volume_vs_prior_median": (dv_t_ / med_ if med_ > 0 else np.inf),
                                 "opposite_break_within_20d": len(opp) > 0, "kept_as_genuine": genuine})
                if not genuine:
                    AC[t_:, col] /= rt
                    AO[t_:, col] /= rt
            Pc[:, col] = np.where(lv[:, col] >= 0, AC[np.clip(lv[:, col], 0, T - 1), col], np.nan)
        rep = pd.DataFrame(rep_rows)
        rep.to_csv(os.path.join(OUT_DIR, "data_repairs_event_breaks.csv"), index=False)
        if len(rep):
            p(f"登記後更動 2 (c)：主樣本有 {rep.symbol.nunique()} 檔在上市後 760 日內出現斷點，共 {len(rep)} 個；"
              f"其中 {int(rep.kept_as_genuine.sum())} 個判為真實漲跌保留，{int((~rep.kept_as_genuine).sum())} 個視為資料錯誤（該日報酬歸零）。")

    # 人工抽查名單（固定種子）
    rng = np.random.RandomState(SEED)
    surv = S.symbol.tolist()
    pool_rm = c[(~c.main) & (~c.f3_dup) & (c.f4 | c.f5 | c.f6 | c.f7 | c.f8 | c.f9) & (~c.f10) & (~c.f11)].sort_values("symbol")
    pick_s = sorted(rng.choice(surv, size=min(20, len(surv)), replace=False).tolist())
    pick_r = sorted(rng.choice(pool_rm.symbol.tolist(), size=min(20, len(pool_rm)), replace=False).tolist())
    hc_cols = ["symbol", "name", "exchange", "first_date", "last_date", "ipo_date", "first_close", "dv_med", "v0_ratio",
               "lead_zero_rows", "f4", "f5", "f6_sib", "f7", "f7_share", "f7_med", "f8_before", "f8_after", "f9", "removed_by"]
    c[c.symbol.isin(pick_s)][hc_cols].to_csv(os.path.join(OUT_DIR, "handcheck_survivors_draw.csv"), index=False)
    c[c.symbol.isin(pick_r)][hc_cols].to_csv(os.path.join(OUT_DIR, "handcheck_removals_draw.csv"), index=False)
    p(f"人工抽查：主樣本抽 {len(pick_s)} 檔；「只因 F4–F9 被移除、F10 與 F11 會通過」的共 {len(pool_rm)} 檔，抽 {len(pick_r)} 檔。名單見 handcheck_*_draw.csv。")
    c.drop(columns=["dupkey", "lname"]).to_csv(os.path.join(OUT_DIR, "candidates_all_flags.csv"), index=False)
    if "--sample-only" in sys.argv:
        open(os.path.join(OUT_DIR, "summary_sample_only.txt"), "w").write("\n".join(LINES) + "\n")
        return

    # ---- 對照組配對 --------------------------------------------------------------------------------
    ctrl_ok = np.array([bool(CTRL_FORM_RE.match(b)) and not F4_RE.search(nm) and not F5_RE.search(nm)
                        for b, nm in zip(u.base.values, u.lname.values)])
    ctrl_cols = np.where(ctrl_ok)[0]
    ctrl_grp = u.grp.values[ctrl_cols]
    ctrl_first = first_idx[ctrl_cols]
    ctrl_last = last_idx[ctrl_cols]
    pool_cache = {}

    def pool(a):
        if a in pool_cache:
            return pool_cache[a]
        out = {0: (np.array([]), np.array([], dtype=int)), 1: (np.array([]), np.array([], dtype=int))}
        if a >= SEASONED:
            lo = max(0, a - CTRL_WIN + 1)
            win = DV[lo:a + 1][:, ctrl_cols]
            cnt = np.isfinite(win).sum(axis=0)
            med = np.nanmedian(win, axis=0)
            lvi = lv[a, ctrl_cols]
            craw = C[np.clip(lvi, 0, T - 1), ctrl_cols]
            el = (ctrl_first <= a - SEASONED) & (ctrl_last >= a) & (cnt >= CTRL_MIN) & (craw >= CTRL_PX) & (med > 0)
            if REPAIR:
                el &= (cbrk[min(T - 1, a + 290), ctrl_cols] - cbrk[max(0, a - 60), ctrl_cols]) == 0
            for g in (0, 1):
                m = el & (ctrl_grp == g)
                lg = np.log(med[m].astype(float))
                o = np.argsort(lg)
                out[g] = (lg[o], ctrl_cols[m][o])
        pool_cache[a] = out
        return out

    def match(a, ev_dv, g, self_col):
        if a < 0 or not (ev_dv is not None and np.isfinite(ev_dv) and ev_dv > 0):
            return None
        logs, cols = pool(a)[g]
        if len(cols) < N_CTRL + 1:
            return None
        x = math.log(ev_dv)
        pos = int(np.searchsorted(logs, x))
        lo, hi = max(0, pos - 8), min(len(cols), pos + 8)
        cand = sorted((abs(logs[k] - x), int(cols[k])) for k in range(lo, hi) if cols[k] != self_col)
        if len(cand) < N_CTRL:
            return None
        return np.array([cc_ for _, cc_ in cand[:N_CTRL]])

    def dv_window(col, lo, hi, min_n):
        w = DV[max(lo, 0):hi + 1, col]
        if int(np.isfinite(w).sum()) < min_n:
            return np.nan
        return float(np.nanmedian(w))

    def cc(col, a, b):
        return Pc[b, col] / Pc[a, col] - 1

    def ctrl_cc(cols, a, b):
        return float(np.nanmean(Pc[b, cols] / Pc[a, cols] - 1))

    def ctrl_oc(cols, e, x):
        po = np.where(np.isfinite(AO[e, cols]), AO[e, cols], Pc[e, cols])
        return float(np.nanmean(Pc[x, cols] / po - 1))

    def entry(col, e):
        for k in range(0, 6):
            d = e + k
            if d > T - 1:
                return None
            if valid[d, col]:
                px = AO[d, col] if np.isfinite(AO[d, col]) else AC[d, col]
                return d, float(px)
        return None

    def u_index(d0, days):
        tgt = cal_dt[d0] + np.timedelta64(days, "D")
        k = int(np.searchsorted(cal_dt, tgt, side="left"))
        return k if k <= T - 1 else None

    def vol_ratio(cols, n0, n1, d0_, d1_):
        """log( 平均股數[n0..n1] ÷ 平均股數[d0_..d1_] )；cols 可為單一欄或多欄（多欄取各欄 log 比值的平均）。"""
        cols = np.atleast_1d(cols)
        num = V[n0:n1 + 1][:, cols].astype(float)
        den = V[d0_:d1_ + 1][:, cols].astype(float)
        okc = (np.isfinite(num).sum(0) >= 3) & (np.isfinite(den).sum(0) >= 20)
        with np.errstate(all="ignore"):
            r = np.nanmean(num, axis=0) / np.nanmean(den, axis=0)
        r = r[okc & np.isfinite(r) & (r > 0)]
        return float(np.mean(np.log(r))) if len(r) else np.nan

    # ---- 逐事件計算 --------------------------------------------------------------------------------
    D = {}

    def slot(key):
        if key not in D:
            D[key] = {k: np.full(nS, np.nan) for k in ("ar_m", "ar_iwo", "ar_qqq", "raw", "raw_m", "raw_iwo", "raw_qqq")}
            D[key]["month"] = np.array([""] * nS, dtype=object)
            D[key]["delist"] = np.zeros(nS, dtype=bool)
        return D[key]

    def put(key, i, month, r, rm, ri, rq, delist):
        s = slot(key)
        s["month"][i] = month
        s["raw"][i], s["raw_m"][i], s["raw_iwo"][i], s["raw_qqq"][i] = r, rm, ri, rq
        s["ar_m"][i], s["ar_iwo"][i], s["ar_qqq"][i] = r - rm, r - ri, r - rq
        s["delist"][i] = delist

    ev = {k: np.full(nS, np.nan) for k in ("U", "U90", "own_ret", "dv_u", "hc_entry", "hc_exit63", "hd_trig", "hd_entry",
                                           "vol_evt", "vol_post", "vol_evt90", "vol_evt_stock", "vol_post_stock")}
    ctrl_sets = {"A": [None] * nS, "BC": [None] * nS, "BC90": [None] * nS, "D": [None] * nS}
    hc_px = np.full(nS, np.nan)
    drop = {"HA_no_ctrl": 0, "U_after_data_end": 0, "dead_before_U-11": 0, "BC_no_ctrl": 0, "HC_no_entry": 0,
            "HD_no_trigger": 0, "HD_no_entry": 0, "HD_no_ctrl": 0, "BC90_no_ctrl": 0}
    PROF = range(-15, 16)
    prof_ar = {d: [] for d in PROF}
    prof_vol = {d: [] for d in PROF}
    prof_vol_c = {d: [] for d in PROF}
    open_gap = []

    for i in range(nS):
        col = int(S.col.values[i])
        d0 = int(S.first_idx.values[i])
        g = int(S.grp.values[i])
        li = int(last_idx[col])
        # H-A
        cA = match(d0 - 1, S.dv_med.values[i], g, col)
        ctrl_sets["A"][i] = cA
        if cA is None:
            drop["HA_no_ctrl"] += 1
        else:
            for h in HA_H:
                b = d0 + h
                if b <= T - 1:
                    put(("H-A", f"第0日收盤→+{h}日"), i, cal_month[d0], cc(col, d0, b), ctrl_cc(cA, d0, b),
                        I_ac[b] / I_ac[d0] - 1, Q_ac[b] / Q_ac[d0] - 1, li < b)
        # H-B / H-C（180 天與 90 天）
        for tag, days in (("", LOCK_DAYS), ("90", LOCK_DAYS_ALT)):
            U = u_index(d0, days)
            if U is None:
                if tag == "":
                    drop["U_after_data_end"] += 1
                continue
            ev["U" + tag][i] = U
            m = U - 11
            if li < m:
                if tag == "":
                    drop["dead_before_U-11"] += 1
                continue
            dvu = dv_window(col, max(d0 + 1, m - CTRL_WIN + 1), m, 30)
            cB = match(m, dvu, g, col)
            ctrl_sets["BC" + tag][i] = cB
            if tag == "":
                ev["dv_u"][i] = dvu
            if cB is None:
                drop["BC" + tag + "_no_ctrl"] += 1
                continue
            mon = cal_month[U]
            for name, a, b in (("[U−10,U−1]", U - 11, U - 1), ("[U,U+5]", U - 1, U + 5), ("[U−10,U+5]", U - 11, U + 5)):
                if b <= T - 1 and li >= a:
                    put(("H-B" + tag, name), i, mon, cc(col, a, b), ctrl_cc(cB, a, b),
                        I_ac[b] / I_ac[a] - 1, Q_ac[b] / Q_ac[a] - 1, li < b)
            if U + 5 <= T - 1 and li >= U - 1:
                vs = vol_ratio(col, U, U + 5, U - 40, U - 1)
                vcn = vol_ratio(cB, U, U + 5, U - 40, U - 1)
                ev["vol_evt" + tag][i] = vs - vcn
                if tag == "":
                    ev["vol_evt_stock"][i] = vs
            if tag == "":
                if U + 45 <= T - 1 and li >= U + 6:
                    vs = vol_ratio(col, U + 6, U + 45, U - 40, U - 1)
                    ev["vol_post"][i] = vs - vol_ratio(cB, U + 6, U + 45, U - 40, U - 1)
                    ev["vol_post_stock"][i] = vs
                if U + 5 <= T - 1:
                    ev["own_ret"][i] = cc(col, d0, U + 5)
                if U + 15 <= T - 1 and li >= U + 15:
                    base_s = np.nanmean(V[U - 40:U - 15, col].astype(float))
                    base_c = np.nanmean(V[U - 40:U - 15][:, cB].astype(float), axis=0)
                    for d in PROF:
                        prof_ar[d].append(cc(col, U + d - 1, U + d) - ctrl_cc(cB, U + d - 1, U + d))
                        if base_s > 0 and np.isfinite(V[U + d, col]):
                            prof_vol[d].append(float(V[U + d, col]) / base_s)
                            with np.errstate(all="ignore"):
                                prof_vol_c[d].append(float(np.nanmean(V[U + d, cB].astype(float) / base_c)))
            # H-C
            for etag, off, hs in ((("H-C" + tag), 6, HC_H if tag == "" else [63]),) + ((("H-C進場U+21", 21, HC_H),) if tag == "" else ()):
                ent = entry(col, U + off)
                if ent is None:
                    if etag == "H-C":
                        drop["HC_no_entry"] += 1
                    continue
                e, px = ent
                if etag == "H-C":
                    ev["hc_entry"][i] = e
                    hc_px[i] = px
                    if np.isfinite(AO[e, col]):
                        open_gap.append(AO[e, col] / AC[e, col])
                for h in hs:
                    x = e + h - 1
                    if x <= T - 1:
                        put((etag, f"抱{h}日"), i, mon, Pc[x, col] / px - 1, ctrl_oc(cB, e, x),
                            I_ac[x] / I_ao[e] - 1, Q_ac[x] / Q_ao[e] - 1, li < x)
                        if etag == "H-C" and h == 63:
                            ev["hc_exit63"][i] = x
        # H-D
        hi = min(d0 + HD_LOOK, li, T - 1)
        seg = Pc[d0:hi + 1, col]
        rm_ = np.maximum.accumulate(seg)
        hit = np.where((seg <= (1 - HD_DD) * rm_) & valid[d0:hi + 1, col])[0]
        if len(hit) == 0:
            drop["HD_no_trigger"] += 1
        else:
            t = d0 + int(hit[0])
            ev["hd_trig"][i] = t
            ent = entry(col, t + 1)
            cD = match(t, dv_window(col, max(d0 + 1, t - CTRL_WIN + 1), t, 20), g, col)
            ctrl_sets["D"][i] = cD
            if ent is None:
                drop["HD_no_entry"] += 1
            elif cD is None:
                drop["HD_no_ctrl"] += 1
            else:
                e, px = ent
                ev["hd_entry"][i] = e
                for h in HD_H:
                    x = e + h - 1
                    if x <= T - 1:
                        put(("H-D", f"抱{h}日"), i, cal_month[t], Pc[x, col] / px - 1, ctrl_oc(cD, e, x),
                            I_ac[x] / I_ao[e] - 1, Q_ac[x] / Q_ao[e] - 1, li < x)
    p(f"\n逐事件計算完成（{time.time() - t_start:.0f} 秒）。未能計入的事件：{drop}")
    og = np.array(open_gap)
    p(f"H-C 進場日「還原開盤 ÷ 還原收盤」：中位數 {np.median(og):.3f}，最小 {og.min():.3f}，最大 {og.max():.3f}；"
      f"超出 [0.5, 2] 的 {int(((og < 0.5) | (og > 2)).sum())} 筆。")

    year = S.year.values
    conf = S.confirmed.values.astype(bool)
    volsig = S.volsig.values.astype(bool)
    ex2021 = ~np.isin(year, ["2020", "2021"])

    def lag_of(key):
        mm = re.findall(r"(\d+)日", key[1])
        if key[0].startswith("H-B") or not mm:
            return 0
        return max(0, math.ceil(int(mm[-1]) / 21) - 1)

    H14 = [("H-A", f"第0日收盤→+{h}日") for h in HA_H] + \
          [("H-B", w) for w in ("[U−10,U−1]", "[U,U+5]", "[U−10,U+5]")] + \
          [("H-C", f"抱{h}日") for h in (21, 63, 126, 252)] + [("H-D", f"抱{h}日") for h in HD_H]

    def halves(d):
        ok = np.isfinite(d["ar_m"])
        ms = sorted(set(d["month"][ok]))
        k = math.ceil(len(ms) / 2)
        first = set(ms[:k])
        h1 = np.array([mo in first for mo in d["month"]]) & ok
        return h1, ok & ~h1, (ms[0], ms[k - 1], ms[k] if k < len(ms) else "", ms[-1])

    half_ranges = {}
    for key in H14:
        d, lg = D[key], lag_of(key)
        cell(key[0], key[1], "老股5檔", "主樣本", d["month"], d["ar_m"], lg, raw_stock=d["raw"], raw_ctrl=d["raw_m"])
        cell(key[0], key[1], "IWO", "主樣本", d["month"], d["ar_iwo"], lg, raw_stock=d["raw"], raw_ctrl=d["raw_iwo"])
        cell(key[0], key[1], "QQQ", "主樣本", d["month"], d["ar_qqq"], lg, raw_stock=d["raw"], raw_ctrl=d["raw_qqq"])
        for nm, mk in (("確認為IPO", conf), ("首日爆量", volsig), ("排除2020–2021上市", ex2021)):
            cell(key[0], key[1], "老股5檔", nm, d["month"][mk], d["ar_m"][mk], lg, raw_stock=d["raw"][mk], raw_ctrl=d["raw_m"][mk])
        h1, h2, rng_ = halves(d)
        half_ranges[key] = rng_
        cell(key[0], key[1], "老股5檔", "事件月份前半", d["month"][h1], d["ar_m"][h1], lg, note=f"{rng_[0]}…{rng_[1]}")
        cell(key[0], key[1], "老股5檔", "事件月份後半", d["month"][h2], d["ar_m"][h2], lg, note=f"{rng_[2]}…{rng_[3]}")
        nd_ = ~d["delist"]
        cell(key[0], key[1], "老股5檔", "排除視窗內下市", d["month"][nd_], d["ar_m"][nd_], lg,
             note=f"視窗內下市比例 {float(d['delist'][np.isfinite(d['ar_m'])].mean()):.2%}")
    dC = D[("H-C", "抱63日")]
    cell("H-C", "抱63日", "IWO", "排除2020–2021上市", dC["month"][ex2021], dC["ar_iwo"][ex2021], 2)
    # 成交量
    monU = np.array([cal_month[int(x)] if np.isfinite(x) else "" for x in ev["U"]], dtype=object)
    cell("H-B", "量：[U,U+5]÷前40日（對數，減對照）", "老股5檔", "主樣本", monU, ev["vol_evt"])
    cell("H-B", "量：[U+6,U+45]÷前40日（對數，減對照）", "老股5檔", "主樣本", monU, ev["vol_post"])
    # 90 天版本
    for w in ("[U−10,U−1]", "[U,U+5]", "[U−10,U+5]"):
        d = D[("H-B90", w)]
        cell("H-B(90天)", w, "老股5檔", "主樣本", d["month"], d["ar_m"], 0, raw_stock=d["raw"], raw_ctrl=d["raw_m"])
    monU90 = np.array([cal_month[int(x)] if np.isfinite(x) else "" for x in ev["U90"]], dtype=object)
    cell("H-B(90天)", "量：[U,U+5]÷前40日（對數，減對照）", "老股5檔", "主樣本", monU90, ev["vol_evt90"])
    d = D[("H-C90", "抱63日")]
    cell("H-C(90天)", "抱63日", "老股5檔", "主樣本", d["month"], d["ar_m"], 2, raw_stock=d["raw"], raw_ctrl=d["raw_m"])
    for h in (21, 63, 126, 252):
        d = D[("H-C進場U+21", f"抱{h}日")]
        cell("H-C(進場U+21)", f"抱{h}日", "老股5檔", "主樣本", d["month"], d["ar_m"], lag_of(("H-C", f"抱{h}日")),
             raw_stock=d["raw"], raw_ctrl=d["raw_m"])

    # ---- H-C 分組 ---------------------------------------------------------------------------------
    base_ok = np.isfinite(dC["ar_m"]) & np.isfinite(ev["own_ret"])
    q1, q2 = np.percentile(ev["own_ret"][base_ok], [100 / 3, 200 / 3])
    own_t = np.where(ev["own_ret"] <= q1, 0, np.where(ev["own_ret"] <= q2, 1, 2)).astype(float)
    own_t[~np.isfinite(ev["own_ret"])] = np.nan
    uyear = np.array([cal[int(x)][:4] if np.isfinite(x) else "" for x in ev["U"]], dtype=object)
    dv_t = np.full(nS, np.nan)
    ok_dv = np.isfinite(dC["ar_m"]) & np.isfinite(ev["dv_u"])
    for y in sorted(set(uyear[ok_dv])):
        mk = ok_dv & (uyear == y)
        if mk.sum() >= 3:
            a1, a2 = np.percentile(ev["dv_u"][mk], [100 / 3, 200 / 3])
            dv_t[mk] = np.where(ev["dv_u"][mk] <= a1, 0, np.where(ev["dv_u"][mk] <= a2, 1, 2))
    TERC = {"自身報酬（第0日收盤→U+5）": (own_t, ["跌最多", "中間", "漲最多"]),
            "成交金額（U年內三等分）": (dv_t, ["小", "中", "大"])}
    for tname, (tv, labs) in TERC.items():
        for h in (21, 63, 126, 252):
            d = D[("H-C", f"抱{h}日")]
            lg = lag_of(("H-C", f"抱{h}日"))
            for k in (0, 1, 2):
                mk = tv == k
                cell("H-C分組", f"抱{h}日", "老股5檔", f"{tname}：{labs[k]}", d["month"][mk], d["ar_m"][mk], lg,
                     raw_stock=d["raw"][mk], raw_ctrl=d["raw_m"][mk])
            diff_cell("H-C分組", f"抱{h}日", "老股5檔", f"{tname}：{labs[0]} − {labs[2]}",
                      d["month"][tv == 0], d["ar_m"][tv == 0], d["month"][tv == 2], d["ar_m"][tv == 2], lg)

    # ---- 描述用：逐日輪廓、逐年 --------------------------------------------------------------------
    prof = pd.DataFrame({"day_rel_U": list(PROF),
                         "n": [len(prof_ar[d]) for d in PROF],
                         "mean_abn_ret": [float(np.nanmean(prof_ar[d])) for d in PROF],
                         "vol_ratio_stock_mean": [float(np.nanmean(prof_vol[d])) for d in PROF],
                         "vol_ratio_stock_median": [float(np.nanmedian(prof_vol[d])) for d in PROF],
                         "vol_ratio_ctrl_mean": [float(np.nanmean(prof_vol_c[d])) for d in PROF]})
    prof["cum_abn_ret"] = prof.mean_abn_ret.cumsum()
    prof.to_csv(os.path.join(OUT_DIR, f"hb_daily_profile{SFX}.csv"), index=False)
    COUNT["prereg_descriptive"] += len(prof) * 3
    okc = np.isfinite(dC["ar_m"])
    by = pd.DataFrame({"U_year": uyear[okc], "ar": dC["ar_m"][okc], "ar_iwo": dC["ar_iwo"][okc], "raw": dC["raw"][okc],
                       "qqq": dC["raw_qqq"][okc]})
    byy = by.groupby("U_year").agg(n=("ar", "size"), mean_ar_vs_ctrl=("ar", "mean"), median_ar_vs_ctrl=("ar", "median"),
                                   mean_ar_vs_iwo=("ar_iwo", "mean"), mean_raw=("raw", "mean"), mean_qqq=("qqq", "mean"))
    byy.to_csv(os.path.join(OUT_DIR, f"hc63_by_U_year{SFX}.csv"))
    COUNT["prereg_descriptive"] += len(byy) * 2

    # ---- 日曆時間投資組合（H-C 主要規格）-----------------------------------------------------------
    def stock_pos(col, e, px):
        x = min(e + 62, T - 1)
        c_ = Pc[e:x + 1, col].astype(float)
        o_ = AO[e:x + 1, col].astype(float).copy()
        prevc = np.concatenate([[px], c_[:-1]])
        o_ = np.where(np.isfinite(o_), o_, prevc)
        o_[0] = px
        return {"e": e, "x": e + 62, "o": o_, "c": c_}

    def basket_pos(cols, e):
        x = min(e + 62, T - 1)
        o0 = np.where(np.isfinite(AO[e, cols]), AO[e, cols], Pc[e, cols]).astype(float)
        c_ = Pc[e:x + 1][:, cols].astype(float)
        o_ = AO[e:x + 1][:, cols].astype(float).copy()
        prevc = np.vstack([o0[None, :], c_[:-1]])
        o_ = np.where(np.isfinite(o_), o_, prevc)
        o_[0] = o0
        return {"e": e, "x": e + 62, "o": np.nanmean(o_ / o0, axis=1), "c": np.nanmean(c_ / o0, axis=1)}

    def simulate(P):
        start = min(pp["e"] for pp in P)
        by_e, by_x = {}, {}
        for pid, pp in enumerate(P):
            by_e.setdefault(pp["e"], []).append(pid)
            by_x.setdefault(pp["x"], []).append(pid)
        held, qv = {}, 1.0
        eq, npos, sw, traded = [1.0], [], [], 0.0

        def rebalance(qv, remove=()):
            vt = qv + sum(held.values())
            names = [k for k in held if k not in remove]
            n = len(names)
            w = min(1.0 / n, CAP) if n else 0.0
            tr = abs(vt * (1 - n * w) - qv)
            for k, v in held.items():
                tr += abs((w * vt if k in names else 0.0) - v)
            vn = vt - COST * tr
            for k in list(held):
                if k in names:
                    held[k] = w * vn
                else:
                    del held[k]
            return vn * (1 - n * w), tr

        for t in range(start, T):
            qv *= Q_ao[t] / Q_ac[t - 1]
            for k in held:
                pp = P[k]
                j = t - pp["e"]
                held[k] *= pp["o"][j] / pp["c"][j - 1]
            if t in by_e:
                for k in by_e[t]:
                    held[k] = 0.0
                qv, tr = rebalance(qv)
                traded += tr
            qv *= Q_ac[t] / Q_ao[t]
            for k in held:
                pp = P[k]
                j = t - pp["e"]
                held[k] *= pp["c"][j] / pp["o"][j]
            if t in by_x:
                qv, tr = rebalance(qv, remove=set(by_x[t]))
                traded += tr
            tot = qv + sum(held.values())
            eq.append(tot)
            npos.append(len(held))
            sw.append(sum(held.values()) / tot)
        eq = np.array(eq)
        yrs = (cal_dt[T - 1] - cal_dt[start - 1]) / np.timedelta64(1, "D") / 365.25
        dd = (eq / np.maximum.accumulate(eq) - 1).min()
        return {"start": cal[start - 1], "end": cal[T - 1], "years": float(yrs), "cagr": float(eq[-1] ** (1 / yrs) - 1),
                "mdd": float(dd), "turnover_per_year": float(traded / 2 / eq.mean() / yrs),
                "avg_positions": float(np.mean(npos)), "max_positions": int(np.max(npos)),
                "avg_stock_weight": float(np.mean(sw)), "final": float(eq[-1])}, eq, start

    ok_pf = np.isfinite(ev["hc_entry"]) & np.array([x is not None for x in ctrl_sets["BC"]])
    P_stock = [stock_pos(int(S.col.values[i]), int(ev["hc_entry"][i]), float(hc_px[i])) for i in np.where(ok_pf)[0]]
    P_ctrl = [basket_pos(ctrl_sets["BC"][i], int(ev["hc_entry"][i])) for i in np.where(ok_pf)[0]]
    pf_s, eq_s, st = simulate(P_stock)
    pf_c, eq_c, _ = simulate(P_ctrl)
    eq_q = np.concatenate([[1.0], Q_ac[st:] / Q_ac[st - 1]])
    yrs = pf_s["years"]
    pf_q = {"cagr": float(eq_q[-1] ** (1 / yrs) - 1), "mdd": float((eq_q / np.maximum.accumulate(eq_q) - 1).min()),
            "final": float(eq_q[-1])}
    pd.DataFrame({"date": cal[st - 1:], "strategy": eq_s, "control_schedule": eq_c, "qqq": eq_q}).to_csv(
        os.path.join(OUT_DIR, "portfolio_daily.csv" if REPAIR else "portfolio_daily_as_registered.csv"), index=False)
    COUNT["prereg_portfolio"] += 3

    # ---- 輸出 -------------------------------------------------------------------------------------
    SFX = "" if REPAIR else "_as_registered"
    R = pd.DataFrame(ROWS)
    R.to_csv(os.path.join(OUT_DIR, f"stats_all_cells{SFX}.csv"), index=False)
    n_pre = COUNT["prereg_cells"]
    bonf, emax = luck_lines(n_pre)

    def get(hyp, window, control, sample):
        r = R[(R.hyp == hyp) & (R.window == window) & (R.control == control) & (R["sample"] == sample)]
        assert len(r) == 1, (hyp, window, control, sample, len(r))
        return r.iloc[0]

    def line(r, lab=None):
        lab = lab or f"{r['hyp']} {r['window']}"
        s = (f"  {lab:<34s} 事件 {int(r['n_events']):>5d}  月數 {int(r['n_months']):>3d}  按月平均 {fmt_pct(r['mean_month'])}"
             f"  t {fmt_t(r['t_month'])}  NW-t {fmt_t(r.get('t_nw'))}")
        if "naive_mean" in r and np.isfinite(r.get("naive_mean", np.nan)):
            s += (f"  | 逐事件(高估) {fmt_pct(r['naive_mean'])} t {fmt_t(r['naive_t'])}  中位數 {fmt_pct(r['median'])}"
                  f"  縮尾按月 {fmt_pct(r['wins_mean_month'])} t {fmt_t(r['wins_t_month'])}  正報酬比例 {r['pct_positive']:.0%}")
        return s

    p(f"\n【2】獨立月數與運氣線")
    p(f"  事前登記的格數 N = {n_pre}。Bonferroni（雙尾 5% ÷ N）的 |t| = {bonf:.2f}；N 個獨立檢定下最大 |t| 的期望值 = {emax:.2f}。")
    p(f"  單一檢定的慣用線是 |t| ≥ 2；這裡要超過 {bonf:.2f} 才算「不像運氣」。本專案過去另有大量挖掘，實際應更嚴。")
    for key in (("H-A", "第0日收盤→+63日"), ("H-B", "[U−10,U+5]"), ("H-C", "抱63日"), ("H-D", "抱63日")):
        r = get(key[0], key[1], "老股5檔", "主樣本")
        p(f"  {key[0]}：{int(r['n_events'])} 個事件，落在 {int(r['n_months'])} 個日曆月。")

    p("\n【3】主表：主樣本，異常報酬＝個股 − 對照（按月平均是判定用；逐事件數字高估顯著性）")
    for ctrl in ("老股5檔", "IWO", "QQQ"):
        p(f" 對照：{ctrl}")
        for key in H14:
            r = get(key[0], key[1], ctrl, "主樣本")
            p(line(r) + f"  | 個股原始 {fmt_pct(r['raw_stock_mean'])} 對照原始 {fmt_pct(r['raw_ctrl_mean'])}")
    p("\n【4】穩健性：對老股5檔")
    for smp in ("確認為IPO", "首日爆量", "排除2020–2021上市", "事件月份前半", "事件月份後半", "排除視窗內下市"):
        p(f" 樣本：{smp}")
        for key in H14:
            r = get(key[0], key[1], "老股5檔", smp)
            p(line(r) + (f"  〔{r['note']}〕" if r["note"] else ""))
    r = get("H-C", "抱63日", "IWO", "排除2020–2021上市")
    p(" 排除2020–2021上市、對 IWO：")
    p(line(r))

    p("\n【5】H-B 成交量與 90 天版本")
    vs_, vp_ = ev["vol_evt_stock"], ev["vol_post_stock"]
    p(f"  個股 [U,U+5] 日均量 ÷ 前40日日均量：平均 {np.nanmean(np.exp(vs_)):.2f} 倍、中位數 {np.exp(np.nanmedian(vs_)):.2f} 倍（{int(np.isfinite(vs_).sum())} 檔）；"
      f"[U+6,U+45]：平均 {np.nanmean(np.exp(vp_)):.2f} 倍、中位數 {np.exp(np.nanmedian(vp_)):.2f} 倍。")
    for w in ("量：[U,U+5]÷前40日（對數，減對照）", "量：[U+6,U+45]÷前40日（對數，減對照）"):
        r = get("H-B", w, "老股5檔", "主樣本")
        p(line(r) + f"  → 相對對照約 {math.exp(r['mean_month']) - 1:+.1%}")
    for w in ("[U−10,U−1]", "[U,U+5]", "[U−10,U+5]", "量：[U,U+5]÷前40日（對數，減對照）"):
        p(line(get("H-B(90天)", w, "老股5檔", "主樣本")))
    p(line(get("H-C(90天)", "抱63日", "老股5檔", "主樣本")))
    p(" 進場改 U+21 開盤：")
    for h in (21, 63, 126, 252):
        p(line(get("H-C(進場U+21)", f"抱{h}日", "老股5檔", "主樣本")))
    p(" 逐日輪廓（描述用；U−15…U+15 的平均異常報酬累計與量比）見 hb_daily_profile.csv：")
    for d_ in (-15, -10, -5, -1, 0, 1, 2, 3, 5, 10, 15):
        rr_ = prof[prof.day_rel_U == d_].iloc[0]
        p(f"   U{d_:+d}: 累計異常報酬 {fmt_pct(rr_['cum_abn_ret'])}  個股量比 平均 {rr_['vol_ratio_stock_mean']:.2f} 中位 {rr_['vol_ratio_stock_median']:.2f}  對照量比 {rr_['vol_ratio_ctrl_mean']:.2f}")

    p("\n【6】H-C 分組（對老股5檔）")
    p(f"  自身報酬三等分分界：跌最多 ≤ {q1:+.1%} < 中間 ≤ {q2:+.1%} < 漲最多（全體 H-C 事件一起算）。")
    for tname, (tv, labs) in TERC.items():
        p(f" 分組：{tname}")
        for h in (21, 63, 126, 252):
            for k in (0, 1, 2):
                p(line(get("H-C分組", f"抱{h}日", "老股5檔", f"{tname}：{labs[k]}"), lab=f"抱{h}日 {labs[k]}"))
            p(line(get("H-C分組", f"抱{h}日", "老股5檔", f"{tname}：{labs[0]} − {labs[2]}"), lab=f"抱{h}日 {labs[0]}−{labs[2]}"))
    p("\n H-C 抱63日 逐年（描述用；依 U 的年份）")
    with pd.option_context("display.width", 200, "display.float_format", lambda v: f"{v:+.3f}"):
        p(byy.to_string())

    p("\n【7】H-D 觸發情況")
    trig = np.isfinite(ev["hd_trig"])
    kday = (ev["hd_trig"] - S.first_idx.values)[trig]
    p(f"  主樣本 {nS} 檔中，上市後 504 個交易日內曾比最高收盤低 50% 以上的有 {int(trig.sum())} 檔（{trig.mean():.1%}）；"
      f"觸發日距上市的中位數 {np.median(kday):.0f} 個交易日。")

    p("\n【8】日曆時間投資組合（H-C 主要規格；每邊 10 個基點）")
    p(f"  期間 {pf_s['start']} → {pf_s['end']}（{pf_s['years']:.1f} 年），事件 {len(P_stock)} 個。")
    p(f"  策略（事件股＋QQQ）：CAGR {pf_s['cagr']:+.2%}  最大回撤 {pf_s['mdd']:.1%}  年周轉 {pf_s['turnover_per_year']:.2f} 倍"
      f"  平均持有 {pf_s['avg_positions']:.1f} 檔（最多 {pf_s['max_positions']}）  平均個股權重 {pf_s['avg_stock_weight']:.0%}")
    p(f"  同時間表換成對照股籃子：CAGR {pf_c['cagr']:+.2%}  最大回撤 {pf_c['mdd']:.1%}  年周轉 {pf_c['turnover_per_year']:.2f} 倍")
    p(f"  100% QQQ：CAGR {pf_q['cagr']:+.2%}  最大回撤 {pf_q['mdd']:.1%}")

    # ---- 判定 -------------------------------------------------------------------------------------
    m = get("H-C", "抱63日", "老股5檔", "主樣本")
    h1 = get("H-C", "抱63日", "老股5檔", "事件月份前半")
    h2 = get("H-C", "抱63日", "老股5檔", "事件月份後半")
    ex = get("H-C", "抱63日", "老股5檔", "排除2020–2021上市")
    iw = get("H-C", "抱63日", "IWO", "主樣本")
    bars = {
        "1_mean_ge_3pp_and_t_ge_3": bool(m["mean_month"] >= 0.03 and m["t_month"] >= 3.0),
        "2_both_halves_positive_t_ge_1.5": bool(h1["mean_month"] > 0 and h1["t_month"] >= 1.5 and h2["mean_month"] > 0 and h2["t_month"] >= 1.5),
        "3_positive_ex_2020_2021": bool(ex["mean_month"] > 0),
        "4_positive_vs_IWO": bool(iw["mean_month"] > 0 and m["mean_month"] > 0),
        "5_portfolio_cagr_beats_QQQ": bool(pf_s["cagr"] > pf_q["cagr"]),
    }
    passed = all(bars.values())
    b3 = get("H-B", "[U−10,U+5]", "老股5檔", "主樣本")
    b1 = get("H-B", "[U−10,U−1]", "老股5檔", "主樣本")
    b2 = get("H-B", "[U,U+5]", "老股5檔", "主樣本")
    p("\n【9】判定（H-C 主要規格：U+6 開盤、抱 63 日、主樣本、對老股5檔）")
    p(f"  (1) 按月平均 ≥ +3pp 且 t ≥ 3.0：{fmt_pct(m['mean_month'])}、t {fmt_t(m['t_month'])} → {'過' if bars['1_mean_ge_3pp_and_t_ge_3'] else '不過'}")
    p(f"  (2) 前半、後半都為正且 t ≥ 1.5：前半 {fmt_pct(h1['mean_month'])} t {fmt_t(h1['t_month'])}；後半 {fmt_pct(h2['mean_month'])} t {fmt_t(h2['t_month'])}"
      f" → {'過' if bars['2_both_halves_positive_t_ge_1.5'] else '不過'}")
    p(f"  (3) 排除 2020–2021 上市後仍為正：{fmt_pct(ex['mean_month'])} t {fmt_t(ex['t_month'])} → {'過' if bars['3_positive_ex_2020_2021'] else '不過'}")
    p(f"  (4) 對 IWO 也為正：{fmt_pct(iw['mean_month'])} t {fmt_t(iw['t_month'])} → {'過' if bars['4_positive_vs_IWO'] else '不過'}")
    p(f"  (5) 投資組合 CAGR 高於 QQQ：{pf_s['cagr']:+.2%} 對 {pf_q['cagr']:+.2%} → {'過' if bars['5_portfolio_cagr_beats_QQQ'] else '不過'}")
    p(f"  總判定：{'過門檻（僅為提名，須前瞻測試）' if passed else '未過門檻'}")
    hb_neg = bool(b3["mean_month"] < 0 and abs(b3["t_month"]) >= bonf)
    p(f"  H-B：[U−10,U+5] 按月平均 {fmt_pct(b3['mean_month'])}、t {fmt_t(b3['t_month'])}；運氣線 |t| ≥ {bonf:.2f} → "
      f"{'為負且超過運氣線' if hb_neg else ('為負但未超過運氣線' if b3['mean_month'] < 0 else '不為負')}。"
      f"其中 U 之前 [U−10,U−1] {fmt_pct(b1['mean_month'])}（t {fmt_t(b1['t_month'])}），U 之後 [U,U+5] {fmt_pct(b2['mean_month'])}（t {fmt_t(b2['t_month'])}）。")

    if REPAIR and os.path.exists(os.path.join(OUT_DIR, "verdict_as_registered.json")):
        v0 = json.load(open(os.path.join(OUT_DIR, "verdict_as_registered.json")))
        p("  對照：「完全照登記、不做資料修正」版本的同一組門檻（verdict_as_registered.json）")
        p(f"    H-C 主要規格 按月平均 {v0['H_C_primary']['mean_month'] * 100:+.2f}%、t {v0['H_C_primary']['t_month']:+.2f}；"
          f"五條門檻 {v0['bars']} → {v0['verdict_H_C']}")
        p(f"    H-B [U−10,U+5] {v0['H_B']['U-10_to_U+5'][0] * 100:+.2f}%（t {v0['H_B']['U-10_to_U+5'][1]:+.2f}）；"
          f"[U−10,U−1] {v0['H_B']['U-10_to_U-1'][0] * 100:+.2f}%（t {v0['H_B']['U-10_to_U-1'][1]:+.2f}）；"
          f"[U,U+5] {v0['H_B']['U_to_U+5'][0] * 100:+.2f}%（t {v0['H_B']['U_to_U+5'][1]:+.2f}，對照組含資料錯誤）")

    post_hoc(locals())

    p("\n【10】統計量計數")
    p(f"  事前登記：{COUNT['prereg_cells']} 格（判定與運氣線用）；同格伴隨數字 {COUNT['prereg_companions']} 個；"
      f"描述用數字 {COUNT['prereg_descriptive']} 個；投資組合 {COUNT['prereg_portfolio']} 條線。")
    p(f"  事後探索：{COUNT['posthoc_cells']} 格、其他 {COUNT['posthoc_other']} 個。")
    over = R[(R.kind == "prereg") & (R.t_month.abs() >= bonf)]
    p(f"  事前登記的格子中 |t| ≥ {bonf:.2f} 的有 {len(over)} 格：")
    for _, r in over.iterrows():
        p(f"    {r['hyp']} | {r['window']} | {r['control']} | {r['sample']}：{fmt_pct(r['mean_month'])} t {fmt_t(r['t_month'])}（{int(r['n_events'])} 事件、{int(r['n_months'])} 月）")

    # 逐事件檔
    E = S[["symbol", "name", "exchange", "first_date", "last_date", "ipo_date", "year", "confirmed", "volsig", "first_close",
           "dv_med", "v0_ratio", "is_delisted"]].copy()
    E["U_date"] = [cal[int(x)] if np.isfinite(x) else "" for x in ev["U"]]
    E["own_ret_d0_to_U5"] = ev["own_ret"]
    E["own_tercile"] = own_t
    E["dv_tercile_in_U_year"] = dv_t
    E["hc_entry_date"] = [cal[int(x)] if np.isfinite(x) else "" for x in ev["hc_entry"]]
    E["hd_trigger_date"] = [cal[int(x)] if np.isfinite(x) else "" for x in ev["hd_trig"]]
    E["vol_evt_log_abn"] = ev["vol_evt"]
    for key, d in D.items():
        nm = f"{key[0]}|{key[1]}"
        E[nm + "|raw"] = d["raw"]
        E[nm + "|ar_ctrl"] = d["ar_m"]
        E[nm + "|ar_iwo"] = d["ar_iwo"]
        E[nm + "|ar_qqq"] = d["ar_qqq"]
        E[nm + "|delist"] = d["delist"]
    for nm_, cs in ctrl_sets.items():
        E["ctrl_" + nm_] = ["" if x is None else ",".join(univ[j] for j in x) for x in cs]
    E.to_csv(os.path.join(OUT_DIR, f"events{SFX}.csv"), index=False)

    p("\n" + POST_REGISTRATION_LOG)
    p(f"\n總執行時間 {time.time() - t_start:.0f} 秒。")
    verdict = {
        "study": TAG, "run_date": "2026-12-04", "data_end": END,
        "prereg_sha256_docstring": doc_hash, "prereg_sha256_frozen": frozen_hash, "prereg_hash_match": doc_hash == frozen_hash,
        "sample": {"main": int(nS), "confirmed_ipo": int(conf.sum()), "first_day_volume_signature": int(volsig.sum()),
                   "handcheck_removal_pool": int(len(pool_rm))},
        "counts": dict(COUNT), "luck_line_bonferroni_abs_t": round(bonf, 3), "expected_max_abs_t": round(emax, 3),
        "H_C_primary": {"n_events": int(m["n_events"]), "n_months": int(m["n_months"]), "mean_month": float(m["mean_month"]),
                        "t_month": float(m["t_month"]), "t_nw": float(m["t_nw"]), "wins_mean_month": float(m["wins_mean_month"]),
                        "median": float(m["median"])},
        "bars": bars, "verdict_H_C": "過門檻（僅提名）" if passed else "未過門檻",
        "H_B": {"U-10_to_U+5": [float(b3["mean_month"]), float(b3["t_month"])], "U-10_to_U-1": [float(b1["mean_month"]), float(b1["t_month"])],
                "U_to_U+5": [float(b2["mean_month"]), float(b2["t_month"])], "negative_beyond_luck_line": hb_neg},
        "portfolio": {"strategy": pf_s, "control_schedule": pf_c, "qqq": pf_q},
        "dropped_events": drop,
    }
    verdict["data_version"] = "repaired (post-registration change 2)" if REPAIR else "as registered (no data repair)"
    json.dump(verdict, open(os.path.join(OUT_DIR, f"verdict{SFX}.json"), "w"), ensure_ascii=False, indent=2)
    pd.DataFrame(ROWS).to_csv(os.path.join(OUT_DIR, f"stats_all_cells{SFX}.csv"), index=False)
    open(os.path.join(OUT_DIR, f"summary{SFX}.txt"), "w", encoding="utf-8").write("\n".join(LINES) + "\n")


def post_hoc(ctx):
    """事後探索（看過結果之後才加的東西全部放這裡；不影響判定；另外計數）。"""
    g = ctx
    c, S, D, H14, lag_of = g["c"], g["S"], g["D"], g["H14"], g["lag_of"]
    Pc, DV, brk = g["Pc"], g["DV"], g["brk"]
    I_ac, Q_ac, cal_month, T = g["I_ac"], g["Q_ac"], g["cal_month"], g["T"]
    conf, volsig = g["conf"], g["volsig"]
    p("\n" + "=" * 100)
    p("事後探索（以下全部是看過結果之後才加的；不影響上面的判定；另外計數）")
    p("=" * 100)
    # PH-1：H-A 的流動性門檻改成「上市當天就知道」的版本，檢查 F11 的事後條件有多大影響
    p("PH-1 H-A 改用不偷看未來的流動性門檻：通過 F1–F10、而且第 0 日成交金額 ≥ 2,000 萬美元（不看第 20–120 日）。")
    p("     只對 IWO 與 QQQ（配對老股需要 F11 那個數字）。非主樣本的股票沒有做斷點修正，視窗內有斷點的事件直接排除。")
    base = c[(~c.f3_dup) & (~c.f4) & (~c.f5) & (~c.f6) & (~c.f7) & (~c.f8) & (~c.f9) & (~c.f10)].copy()
    dv0 = np.array([float(DV[fi, col]) for fi, col in zip(base.first_idx.values, base.col.values)])
    ex = base[dv0 >= 20e6]
    in_main = set(S.symbol)
    n_brk = 0
    for h in HA_H:
        mon, ai, aq = [], [], []
        for sym, col, d0 in zip(ex.symbol.values, ex.col.values, ex.first_idx.values):
            b = d0 + h
            if b > T - 1:
                continue
            if sym not in in_main and brk[d0 + 1:b + 1, col].any():
                n_brk += 1
                continue
            r = Pc[b, col] / Pc[d0, col] - 1
            mon.append(cal_month[d0])
            ai.append(r - (I_ac[b] / I_ac[d0] - 1))
            aq.append(r - (Q_ac[b] / Q_ac[d0] - 1))
        lg = max(0, math.ceil(h / 21) - 1)
        ri = cell("PH-1 H-A(第0日成交金額≥2000萬)", f"第0日收盤→+{h}日", "IWO", "F1–F10＋第0日門檻", mon, ai, lg, kind="posthoc")
        rq = cell("PH-1 H-A(第0日成交金額≥2000萬)", f"第0日收盤→+{h}日", "QQQ", "F1–F10＋第0日門檻", mon, aq, lg, kind="posthoc")
        for lab, r_ in (("IWO", ri), ("QQQ", rq)):
            p(f"  +{h:>3d}日 對{lab}  事件 {int(r_['n_events']):>5d} 月數 {int(r_['n_months']):>3d} 按月平均 {fmt_pct(r_['mean_month'])} t {fmt_t(r_['t_month'])}"
              f" | 逐事件 {fmt_pct(r_['naive_mean'])}  中位數 {fmt_pct(r_['median'])}  縮尾按月 {fmt_pct(r_['wins_mean_month'])} t {fmt_t(r_['wins_t_month'])}  正報酬比例 {r_['pct_positive']:.0%}")
    p(f"  這個樣本 {len(ex)} 檔，其中 {int(ex.symbol.isin(in_main).sum())} 檔也在主樣本；因視窗內有斷點而排除的事件-視窗 {n_brk} 個。")
    # PH-2：最乾淨的交集樣本（確認為 IPO 且首日爆量）
    both = conf & volsig
    p(f"PH-2 最乾淨的交集樣本：確認為 IPO 且首日爆量（{int(both.sum())} 檔），14 格主表，對老股5檔。")
    for key in H14:
        d = D[key]
        r_ = cell("PH-2 " + key[0], key[1], "老股5檔", "確認為IPO且首日爆量", d["month"][both], d["ar_m"][both], lag_of(key), kind="posthoc")
        p(f"  {key[0]} {key[1]:<16s} 事件 {int(r_['n_events']):>5d} 月數 {int(r_['n_months']):>3d} 按月平均 {fmt_pct(r_['mean_month'])} t {fmt_t(r_['t_month'])} NW-t {fmt_t(r_['t_nw'])}"
          f" | 逐事件 {fmt_pct(r_['naive_mean'])}  中位數 {fmt_pct(r_['median'])}  縮尾按月 {fmt_pct(r_['wins_mean_month'])} t {fmt_t(r_['wins_t_month'])}  正報酬比例 {r_['pct_positive']:.0%}")


POST_REGISTRATION_LOG = """登記後的更動紀錄（全部列出）
  1. 看到任何報酬之前的修正（資料錯誤，不是調參數）：第 0 日改為「第一個有成交量的有效日」。
     發現經過：樣本建構完成後、算報酬之前，檢查「首日量比」時看到許多已知的新股（例如 2024 年的大型新股）
     第一列資料是掛牌前 1–3 天、收盤價等於承銷價、成交量為零的佔位資料。
     若照登記文字把它當第 0 日，H-A 會變成「用承銷價買進」，把散戶拿不到的首日漲幅算進去；U 也會早幾天。
     委託規格寫的是「第一個交易日」，零成交量的日子不是交易日，所以這是照規格原意修正。
     事件股與對照股一律同樣處理。F1、F7、F10、F11、首日量比、U 都以修正後的第 0 日為準。
  2. 看到首跑結果之後的修正（資料錯誤，不是調參數；兩個版本都報告）：價格表的斷點處理。
     首跑的幾格出現不可能的數字（對照組 6 天平均 +3,212%、H-D 個股平均 +1,330%）。
     逐檔查原始資料後確認是三種缺陷：還原因子被重複套用、原始價格的分割單位前後不一致或同代號混入另一檔證券、
     清算式配息未還原。登記時的「一天尖刺」過濾抓不到這些（它們不會隔天回復）。
     修正規則 (a)(b)(c) 寫在程式「登記後更動 2」的註解裡，全部是機械規則，沒有逐檔手改。
     事件股中受影響的清單與每個斷點的判定存在 data_repairs_event_breaks.csv。
     樣本建構（F1–F11）不受影響。判定以修正後版本為準，同時列出「完全照登記」版本的五條門檻，
     以 --as-registered 重現（輸出檔名加 _as_registered）。
     另：樣本篩選表多列一欄「從未有成交量」（72 個代號，原本沒列出來，只是補齊計數，樣本不變）。
  3. 事後探索（看過結果之後才加，只有兩項，另計次數，不影響判定）：
     PH-1 H-A 改用「第 0 日成交金額 ≥ 2,000 萬美元」取代 F11（檢查 F11 的事後條件是否灌水了 H-A）。門檻只試這一個。
     PH-2 「確認為 IPO 且首日爆量」的交集樣本重做 14 格主表（人工抽查顯示主樣本混入不少非 IPO）。
  4. 已知但沒有再修的殘留問題：主樣本中至少 6 檔的第 0 日仍是「成交 100 股以下、收盤等於承銷價」的佔位資料
     （第一次修正只處理了成交量為零的情形）。對 H-A 逐事件平均的影響約 +0.09 個百分點，不影響任何判定。"""


if __name__ == "__main__":
    if "--fetch-etf" in sys.argv:
        fetch_etf()
    else:
        main()
