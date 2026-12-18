"""Plain-English explainers for the events in the NEXT 7 DAYS bar.

Each macro event in state/events.json can carry "kind" (a key below). Its
page shows this guide plus the event's own specifics (exp, last, note, and an
optional "detail" RADAR writes about this particular release).

Fields: name, what (what it is), how (how it's built/released),
use (how the Fed and the market read it), hot / cool (what each surprise
usually means for stocks), watch (the part of the release that matters most).
"""

GUIDE = {
    "cpi": {
        "name": "CPI - Consumer Price Index",
        "what": "The government's main inflation number: how much the price of a fixed basket of what "
                "households buy (rent, food, gas, cars, services) changed over the month and the year.",
        "how": "Bureau of Labor Statistics (BLS), monthly around the 10th-15th at 8:30 ET. Built from "
               "roughly 80,000 prices collected across the country. Reported as headline (everything) "
               "and core (without food and energy, which swing a lot).",
        "use": "The single release most likely to change what the Fed does next. Traders compare it "
               "to the forecast within seconds, and rate-hike/cut odds reprice immediately.",
        "hot": "Above forecast - more hike risk, bond yields up, growth/tech and rate-sensitive "
               "stocks (homebuilders, small caps) usually fall.",
        "cool": "Below forecast - hike odds fall, yields drop, broad relief rally, small caps and "
                "growth lead.",
        "watch": "Core month-over-month. 0.2% is roughly in line with the Fed's goal; 0.4%+ is hot.",
    },
    "pce": {
        "name": "PCE - Personal Consumption Expenditures price index",
        "what": "The Fed's preferred inflation measure. Like CPI it tracks prices, but it covers a "
                "wider range of spending (including what insurers and employers pay for you, like "
                "health care) and adjusts when people switch to cheaper goods.",
        "how": "Bureau of Economic Analysis (BEA), monthly near month-end at 8:30 ET, released with "
               "personal income and spending. Because CPI and PPI come out first, economists can "
               "estimate PCE closely - so surprises are usually smaller than CPI's.",
        "use": "The Fed's 2% inflation target is defined in PCE terms, so the Fed's own projections "
               "and speeches quote it. Core PCE year-over-year is the number in its statements.",
        "hot": "Above forecast - confirms inflation is sticky, adds to hike talk, pressure on "
               "rate-sensitive stocks.",
        "cool": "Below forecast - supports the Fed holding or cutting; good for rate-sensitive names.",
        "watch": "Core PCE month-over-month, and the spending number - strong spending plus hot "
                 "prices is the worst mix for hikes.",
    },
    "gdp": {
        "name": "GDP - Gross Domestic Product",
        "what": "The total value of everything the US economy produced, shown as an annualized "
                "growth rate for the quarter. The broadest scorecard of the economy.",
        "how": "BEA, quarterly. Each quarter gets three estimates a month apart (advance, second, "
               "third) as more data comes in. The third estimate is usually a small revision.",
        "use": "Tells whether the economy is growing, slowing or shrinking (two negative quarters "
               "is the rule-of-thumb recession). The Fed watches it, but inflation and jobs drive "
               "decisions more.",
        "hot": "Strong growth - good for earnings, but if inflation is the worry it can mean more "
               "hike pressure.",
        "cool": "Weak growth - recession fears, cyclicals fall, but bond yields drop and rate cuts "
                "look more likely.",
        "watch": "Revisions are usually small. The 'core' number (final sales to private buyers) "
                 "shows underlying demand better than headline.",
    },
    "claims": {
        "name": "Weekly jobless claims",
        "what": "How many people filed for unemployment benefits for the first time last week. The "
                "fastest read on layoffs.",
        "how": "Department of Labor, every Thursday 8:30 ET (moved earlier for holidays). Weekly "
               "numbers are noisy, so the 4-week average is the trend.",
        "use": "A steady rise in claims is one of the earliest recession warnings. The Fed treats a "
               "weakening labor market as a reason to go easier on rates.",
        "hot": "Claims jump - layoffs rising: bad for the economy, but it lowers hike odds.",
        "cool": "Claims fall/stay low - labor market tight: good economy, keeps hike risk alive.",
        "watch": "The trend over several weeks matters far more than any single week.",
    },
    "jobs": {
        "name": "Jobs report (nonfarm payrolls + unemployment rate)",
        "what": "How many jobs the economy added last month, the unemployment rate, and how fast "
                "wages are rising.",
        "how": "BLS, usually the first Friday of the month at 8:30 ET. Two surveys: one of "
               "businesses (payrolls, wages) and one of households (unemployment rate). Prior months "
               "get revised.",
        "use": "Half of the Fed's mandate is maximum employment, so this sits next to CPI as the "
               "biggest scheduled market mover.",
        "hot": "Strong jobs and wages - economy fine but more inflation and hike risk; yields up.",
        "cool": "Weak jobs - slowdown fears, but rate relief; defensive and rate-sensitive names "
                "can rally.",
        "watch": "Average hourly earnings (wage inflation) and revisions to prior months.",
    },
    "ppi": {
        "name": "PPI - Producer Price Index",
        "what": "Inflation at the wholesale level: prices businesses receive for goods and services.",
        "how": "BLS, monthly, usually right around CPI. Parts of it feed straight into PCE.",
        "use": "An early hint of where consumer prices are heading, and used to estimate PCE.",
        "hot": "Cost pressure building - can lead to hotter CPI/PCE later.",
        "cool": "Pipeline inflation easing.",
        "watch": "The pieces that feed PCE (health care, airfares, portfolio management fees).",
    },
    "fomc": {
        "name": "FOMC rate decision",
        "what": "The Federal Reserve's policy committee sets the federal funds rate - the base "
                "interest rate that drives mortgage, loan and bond rates.",
        "how": "Eight scheduled two-day meetings a year. Statement at 2:00 ET, chair's press "
               "conference at 2:30. Four meetings a year also include the 'dot plot' of where each "
               "member expects rates to go.",
        "use": "Markets price the decision ahead of time (see CME FedWatch odds). The surprise is "
               "usually in the wording and the press conference, not the decision itself.",
        "hot": "Hawkish (hike, or signals more hikes) - yields up, stocks down, rate-sensitive "
               "names hit hardest.",
        "cool": "Dovish (cut, or signals cuts) - broad rally, small caps and homebuilders lead.",
        "watch": "Changes in the statement wording, the dot plot, and the chair's tone in Q&A.",
    },
    "fomc_minutes": {
        "name": "FOMC minutes",
        "what": "The detailed write-up of the Fed's last meeting: what members argued about, who "
                "wanted what, and what would change their minds.",
        "how": "Released three weeks after each meeting at 2:00 ET.",
        "use": "Shows how close the committee was to a different decision. Markets look for how "
               "many members leaned toward hiking or cutting.",
        "hot": "Hawkish - more members open to hikes than expected: yields up, stocks down.",
        "cool": "Dovish - broad agreement to hold or ease: relief for rate-sensitive names.",
        "watch": "Phrases like 'many' vs 'some' participants, and any talk of the next move.",
    },
    "fed_speech": {
        "name": "Fed speaker",
        "what": "A Fed official speaking publicly about the economy and rates.",
        "how": "Constant between meetings; goes quiet in the 'blackout' week before each meeting.",
        "use": "Officials use speeches to prepare markets for the next move. The chair moves "
               "markets most; voting members next.",
        "hot": "Hawkish tone - hike odds up, yields up.",
        "cool": "Dovish tone - hike odds down.",
        "watch": "Whether they push back on what the market is pricing.",
    },
    "umich": {
        "name": "University of Michigan consumer sentiment",
        "what": "A survey of how confident households feel about their finances and the economy, "
                "including what inflation they expect.",
        "how": "Preliminary reading mid-month, final at month-end, 10:00 ET. The final usually "
               "moves little from the preliminary.",
        "use": "Sentiment alone rarely moves markets, but the inflation-expectations questions do: "
               "the Fed worries if people start expecting high inflation, because that tends to "
               "feed itself.",
        "hot": "Rising inflation expectations - adds to hike pressure.",
        "cool": "Falling inflation expectations - comfort for the Fed.",
        "watch": "1-year and 5-10-year inflation expectations.",
    },
    "confboard": {
        "name": "Conference Board consumer confidence",
        "what": "A survey of household confidence, weighted more toward the job market than the "
                "Michigan survey.",
        "how": "Last Tuesday of the month, 10:00 ET.",
        "use": "A read on whether consumers will keep spending - matters for retail and consumer "
               "names more than for the whole market.",
        "hot": "Confidence up - good for consumer stocks.",
        "cool": "Confidence down, especially 'jobs hard to get' rising - an early labor-market "
                "warning.",
        "watch": "The 'jobs plentiful vs hard to get' gap.",
    },
    "boj": {
        "name": "Bank of Japan rate decision",
        "what": "Japan's central bank setting its interest rate. For decades Japanese rates were "
                "near zero, so investors borrowed cheap yen to buy higher-yielding assets "
                "elsewhere - the 'yen carry trade'.",
        "how": "Eight meetings a year; the announcement lands overnight US time.",
        "use": "When Japan raises rates faster than expected, that cheap-yen trade unwinds: "
               "investors sell other assets (often US tech) to pay back yen. That's what caused the "
               "sharp global drop in August 2024.",
        "hot": "Bigger or faster hikes than expected - yen jumps, risk of a fast selloff in "
               "crowded US trades.",
        "cool": "As expected or slower - usually a non-event for US stocks.",
        "watch": "The yen's move overnight and any hint of further hikes.",
    },
    "witching": {
        "name": "Quad witching + index rebalance",
        "what": "The quarterly day when stock options, index options, index futures and single-stock "
                "futures all expire at once. In December it coincides with the S&P 500's quarterly "
                "rebalance.",
        "how": "Third Friday of March, June, September and December. Most action is in the final "
               "hour and the closing auction.",
        "use": "Not an economic signal - it's plumbing. Funds rolling and closing positions create "
               "huge volume and odd price moves that often reverse the next week.",
        "hot": "Sharp moves into the close, especially in stocks being added to or dropped from "
               "indexes.",
        "cool": "Often quiet in price despite the volume.",
        "watch": "Don't read much into the day's moves; be careful with tight limit orders near the "
                 "close.",
    },
    "holiday": {
        "name": "Market holiday / early close",
        "what": "Days the stock market is closed or closes early (1:00 ET).",
        "how": "Set by NYSE/Nasdaq each year.",
        "use": "Thin holiday volume can exaggerate moves. Bond markets often close early too.",
        "hot": "-",
        "cool": "-",
        "watch": "GTC orders stay working; data releases may shift dates around holidays.",
    },
    "retail": {
        "name": "Retail sales",
        "what": "How much consumers spent at stores, restaurants and online last month.",
        "how": "Census Bureau, mid-month 8:30 ET.",
        "use": "Consumer spending is about two-thirds of the economy, so this is a key growth read.",
        "hot": "Strong spending - good for retailers, but adds to inflation worries.",
        "cool": "Weak spending - slowdown fears; hurts consumer names.",
        "watch": "The 'control group' (excludes autos, gas, building materials, food service).",
    },
    "ism": {
        "name": "ISM manufacturing / services",
        "what": "Surveys of purchasing managers on orders, production, hiring and prices. Above 50 "
                "means expanding, below 50 means shrinking.",
        "how": "Manufacturing on the 1st business day, services on the 3rd, 10:00 ET.",
        "use": "One of the earliest reads on the month; the prices-paid part hints at inflation.",
        "hot": "Strong and rising prices - growth fine, inflation risk.",
        "cool": "Below 50 and falling - slowdown signal.",
        "watch": "New orders and prices paid.",
    },
    "jolts": {
        "name": "JOLTS job openings",
        "what": "How many jobs are open, and how many people quit or were laid off.",
        "how": "BLS, monthly, data is about two months old.",
        "use": "Shows how tight the labor market is; the Fed watches openings per unemployed person.",
        "hot": "Openings rise - tight labor, wage pressure.",
        "cool": "Openings and quits fall - labor market cooling.",
        "watch": "The quits rate (people quit when they're confident of finding a better job).",
    },
    "housing": {
        "name": "Housing data (starts, home sales, builder confidence)",
        "what": "How many homes are being built and sold, and how builders feel.",
        "how": "Various: NAHB builder index mid-month, housing starts, existing and new home sales "
               "through the month.",
        "use": "Housing is the most rate-sensitive part of the economy, so it shows how hard Fed "
               "policy is biting.",
        "hot": "Stronger sales/starts - good for homebuilders and suppliers.",
        "cool": "Weaker - bad for homebuilders, but supports the case for lower rates.",
        "watch": "New home sales and builder incentives (price cuts squeeze builder margins).",
    },
    "auction": {
        "name": "Treasury auction",
        "what": "The government selling new bonds. Weak demand forces higher yields.",
        "how": "Scheduled weekly; the 10-year and 30-year auctions get the most attention, 1:00 ET.",
        "use": "A weak auction pushes long-term rates (and mortgage rates) up, which hurts stocks.",
        "hot": "Weak demand - yields jump, stocks dip.",
        "cool": "Strong demand - yields ease.",
        "watch": "The 'tail' (how far the yield came in above what traders expected).",
    },
    "shutdown": {
        "name": "Government shutdown / debt-ceiling deadline",
        "what": "Congress failing to fund the government, or hitting the borrowing limit.",
        "how": "Deadlines set by law; resolved (or not) by votes.",
        "use": "Shutdowns can delay economic data releases; debt-ceiling standoffs can rattle the "
               "bond market.",
        "hot": "Standoff drags on - volatility, delayed data.",
        "cool": "Deal reached - relief.",
        "watch": "Whether data releases (jobs, CPI) get postponed.",
    },
}


# Which way a HOT reading pushes rates: "up" = hawkish/higher yields,
# "down" = softer (e.g. claims jumping). The stock lists themselves live in
# state/rate_plays.json and are re-audited quarterly by RADAR.
RATE_SIDE = {
    "cpi": "up", "pce": "up", "ppi": "up", "jobs": "up", "fomc": "up", "fomc_minutes": "up",
    "fed_speech": "up", "umich": "up", "retail": "up", "ism": "up", "jolts": "up", "gdp": "up",
    "auction": "up", "claims": "down",
}
