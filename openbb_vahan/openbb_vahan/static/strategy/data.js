// Every number, name and date here is made up. Nothing is read from the archive, a broker or a market.

export const POSITIONS = [
  { strategy: 'MKT_Strategy_1', symbol: 'BANKNIFTY', side: 'BUY', entry: '₹48,250', current: '₹48,890', size: 25, pnl: '+₹16,000', change: '+3.2%', grade: 'A', time: '09:15:23', progress: 75 },
  { strategy: 'MKT_Strategy_1', symbol: 'NIFTY', side: 'SELL', entry: '₹24,180', current: '₹24,050', size: 50, pnl: '+₹6,500', change: '+1.8%', grade: 'B', time: '09:45:11', progress: 60 },
  { strategy: 'MKT_Strategy_2', symbol: 'FINNIFTY', side: 'BUY', entry: '₹19,750', current: '₹19,680', size: 75, pnl: '-₹5,250', change: '-1.4%', grade: 'A', time: '10:20:45', progress: 15 },
  { strategy: 'MKT_Strategy_1', symbol: 'SENSEX', side: 'BUY', entry: '₹72,150', current: '₹72,350', size: 15, pnl: '+₹3,000', change: '+0.9%', grade: 'B', time: '11:15:32', progress: 45 },
  { strategy: 'MKT_Strategy_2', symbol: 'MIDCPNIFTY', side: 'SELL', entry: '₹12,850', current: '₹12,920', size: 100, pnl: '-₹7,000', change: '-2.1%', grade: 'C', time: '12:30:18', progress: 8 },
]

export const REPORTS = [
  { name: 'Monthly Performance Report - Dec 2024', type: 'Performance', strategy: 'All Strategies', period: 'Dec 2024', date: '2024-12-31', generated: '2024-12-31 23:59', status: 'Ready', size: '2.4 MB' },
  { name: 'Risk Analysis - Weekly Summary', type: 'Risk', strategy: 'MKT_Strategy_1', period: 'Week 52, 2024', date: '2024-12-30', generated: '2024-12-30 18:00', status: 'Ready', size: '1.8 MB' },
  { name: 'Attribution by Grade - Q4 2024', type: 'Attribution', strategy: 'All Strategies', period: 'Q4 2024', date: '2024-12-29', generated: '2024-12-29 10:30', status: 'Ready', size: '3.1 MB' },
  { name: 'Daily Trading Summary', type: 'Summary', strategy: 'MKT_Strategy_2', period: '2024-12-31', date: '2024-12-31', generated: 'Scheduled: 18:00', status: 'Generating', size: '-' },
]

// Label, value, colour.
const TRADING_STRIP = [['NAV', '₹12,47,850', 'good'], ['Daily P&L', '+₹18,250', 'good'], ['Return', '+3.98%', 'good'], ['Cash', '₹2,15,420'], ['Positions', '₹10,32,430'], ['Active', '12'], ['Total', '127']]
export const STRIPS = {
  live: TRADING_STRIP,
  analytics: [['Total Return', '+24.78%', 'good'], ['Annualized', '+18.45%', 'good'], ['Sharpe', '1.42', 'good'], ['Sortino', '1.85', 'good'], ['Max DD', '-8.5%', 'bad'], ['Volatility', '15.2%'], ['Beta', '0.85']],
  risk: [['Portfolio VaR', '-₹32,450', 'bad'], ['Current DD', '-2.4%', 'bad'], ['Max DD', '-8.5%', 'bad'], ['Volatility', '15.2%', 'warn'], ['Beta', '0.85'], ['Position Size', '82.7%'], ['Correlation', '0.72']],
  reports: [['Total Reports', '247'], ['Generated Today', '12', 'good'], ['Scheduled', '8'], ['Templates', '15'], ['Storage Used', '2.4GB'], ['Avg Gen Time', '3.2s']],
}

// Points in a box 400 wide and 100 (equity) or 80 (drawdown) high, with 0 at the top.
export const EQUITY = {
  usual: '1M', height: 100, tone: 'good', title: 'Equity Curve Analysis', label: 'Interactive Equity Curve Visualization',
  figures: [['₹12,47,850', 'Current NAV'], ['+₹2,47,850', 'Total P&L'], ['+24.78%', 'Total Return'], ['127', 'Total Trades']],
  lines: {
    '1D': '0,60 50,54 100,58 150,45 200,48 250,36 300,40 350,28 400,24',
    '1W': '0,72 65,66 130,70 200,52 265,46 330,38 400,30',
    '1M': '0,80 80,60 120,65 160,45 200,40 240,30 360,15 400,12',
    '3M': '0,84 40,76 90,79 140,62 190,66 240,46 290,38 340,26 400,12',
    '1Y': '0,90 40,82 80,85 120,70 160,74 200,55 240,58 280,40 320,32 360,20 400,12',
    ALL: '0,95 35,90 70,92 110,78 150,82 190,64 230,68 270,48 310,36 355,24 400,12',
  },
}
export const DRAWDOWN = {
  usual: '3M', height: 80, tone: 'bad', title: 'Drawdown Analysis', label: 'Drawdown Timeline Visualization',
  figures: [['-8.5%', 'Max Drawdown'], ['45 days', 'Max Duration'], ['-2.4%', 'Current DD'], ['12 days', 'Current Duration']],
  lines: {
    '1M': '0,10 60,14 120,28 180,22 240,36 300,26 350,18 400,22',
    '3M': '0,10 50,10 80,25 120,35 160,50 200,40 240,55 280,30 320,15 360,20 400,10',
    '1Y': '0,10 40,18 80,12 120,30 160,24 200,55 240,46 280,28 320,34 360,16 400,20',
    ALL: '0,10 30,15 70,10 110,38 150,20 190,12 230,55 270,42 310,18 350,26 400,20',
  },
}

export const RISK_ANALYSIS = [['Tracking Error', '5.2%'], ['Information Ratio', '1.24'], ['Correlation (NIFTY)', '0.72'], ['Downside Deviation', '9.8%']]
export const GRADES = [['A', '+₹1,85,450'], ['B', '+₹78,200'], ['C', '-₹15,800']]
export const TIME_ANALYSIS = [['45', 'Avg Days/Trade'], ['8', 'Best Month'], ['-3', 'Worst Month'], ['72%', 'Positive Months']]
export const PERFORMANCE = [['67%', 'Win Rate'], ['₹3,250', 'Avg Trade'], ['2.15', 'Profit Factor'], ['1.8', 'Risk/Reward']]
export const STRATEGY_SPLIT = [['MKT_Strategy_1', '+₹1,62,300'], ['MKT_Strategy_2', '+₹85,550']]

export const ALERTS = [['VaR Threshold', '99% VaR approaching limit'], ['Position Concentration', 'BANKNIFTY position exceeds 25%']]
export const RISK_METRICS = [['Tracking Error', '5.2%'], ['Information Ratio', '1.24'], ['Downside Deviation', '9.8%'], ['Calmar Ratio', '2.17']]
// Name, value, limit, share of the bar, colour.
export const LIMITS = [
  ['Position Exposure', '82.7%', '85%', 82.7, 'warn'], ['Daily Loss Limit', '₹12,450', '₹50,000', 24.9, 'good'],
  ['VaR Utilization', '₹32,450', '₹35,000', 92.7, 'bad'], ['Sector Concentration', '45%', '60%', 75, 'good'],
]
export const CORRELATION = [['Assets', 'NIFTY', 'BNF', 'FIN'], ['NIFTY', 1, 0.78, 0.72], ['BNF', 0.78, 1, 0.85], ['FIN', 0.72, 0.85, 1]]

const table = (columns, ...rows) => ({ columns, rows })
const TRADE = ['Trade ID', 'Strategy', 'Symbol', 'Side', 'Entry Price', 'Exit Price', 'Quantity', 'P&L', 'Status']
const CLOSED = [
  ['T-1122', 'MKT_Strategy_1', 'NIFTY', 'BUY', '₹23,940', '₹24,110', 50, '+₹8,500', 'Closed'],
  ['T-1121', 'MKT_Strategy_2', 'BANKNIFTY', 'SELL', '₹48,620', '₹48,410', 25, '+₹5,250', 'Closed'],
  ['T-1120', 'MKT_Strategy_2', 'FINNIFTY', 'BUY', '₹19,820', '₹19,760', 75, '-₹4,500', 'Closed'],
  ['T-1119', 'MKT_Strategy_1', 'SENSEX', 'BUY', '₹71,900', '₹72,240', 15, '+₹5,100', 'Closed'],
]

// Pages the pictures only name: their contents are our own guess.
export const TRADING_TABLES = {
  Strategies: table(['Strategy', 'Status', 'Trades', 'Win Rate', 'P&L', 'Grade'], ['MKT_Strategy_1', 'Active', 74, '70%', '+₹1,62,300', 'A'], ['MKT_Strategy_2', 'Active', 53, '62%', '+₹85,550', 'B'], ['MKT_Strategy_3', 'Paused', 0, '-', '₹0', 'C']),
  Signals: table(['Time', 'Strategy', 'Symbol', 'Side', 'Price', 'Grade', 'Status'], ['12:42:10', 'MKT_Strategy_1', 'NIFTY', 'BUY', '₹24,060', 'A', 'Pending'], ['12:30:15', 'MKT_Strategy_2', 'MIDCPNIFTY', 'SELL', '₹12,850', 'C', 'Filled'], ['11:15:30', 'MKT_Strategy_1', 'SENSEX', 'BUY', '₹72,150', 'B', 'Filled']),
  Conditional: table(['Symbol', 'Condition', 'Order', 'Quantity', 'Status'], ['BANKNIFTY', 'Price above ₹49,200', 'SELL', 25, 'Pending'], ['NIFTY', 'Price below ₹23,900', 'BUY', 50, 'Pending'], ['FINNIFTY', 'Price below ₹19,600', 'SELL', 75, 'Pending']),
  Accounts: table(['Account', 'Type', 'NAV', 'Cash', 'Status'], ['ACC-DEMO-1', 'Trading', '₹8,32,430', '₹1,45,420', 'Active'], ['ACC-DEMO-2', 'Trading', '₹4,15,420', '₹70,000', 'Active']),
  Preferences: table(['Setting', 'Value'], ['Theme', 'Dark'], ['Currency', '₹ INR'], ['Time zone', 'IST'], ['Default page', 'Live Performance']),
  Users: table(['Name', 'Role', 'Last Seen', 'Status'], ['Jane', 'Algo Analytics', '12:45', 'Active'], ['Demo Trader', 'Trader', '12:31', 'Active'], ['Demo Viewer', 'Viewer', 'Yesterday', 'Paused']),
}
export const LIVE_TABLES = {
  'All Trades': table(TRADE, ...POSITIONS.map((p, i) => [`T-${1127 - i}`, p.strategy, p.symbol, p.side, p.entry, '-', p.size, p.pnl, 'Active']), ...CLOSED),
  'Closed Trades': table(TRADE, ...CLOSED),
  Executions: table(['Time', 'Order ID', 'Symbol', 'Side', 'Quantity', 'Price', 'Status'], ...POSITIONS.map((p, i) => [p.time, `O-${5501 + i}`, p.symbol, p.side, p.size, p.entry, 'Filled'])),
  'Audit Log': table(['Time', 'User', 'Event', 'Details'], ['12:30:18', 'System', 'Order filled', 'SELL 100 MIDCPNIFTY at ₹12,850'], ['11:15:32', 'System', 'Order filled', 'BUY 15 SENSEX at ₹72,150'], ['09:10:02', 'Jane', 'Strategy started', 'MKT_Strategy_1'], ['09:08:47', 'Jane', 'Signed in', 'Algo Analytics']),
}
export const ANALYTICS_TABLES = {
  'Performance Metrics': table(['Metric', '1M', '3M', '1Y', 'All'], ['Return', '+3.98%', '+9.12%', '+18.45%', '+24.78%'], ['Sharpe', '1.51', '1.47', '1.42', '1.42'], ['Sortino', '1.92', '1.88', '1.85', '1.85'], ['Max DD', '-2.4%', '-5.1%', '-8.5%', '-8.5%']),
  'Benchmark Comparison': table(['Measure', 'Portfolio', 'NIFTY', 'Difference'], ['Total Return', '+24.78%', '+16.30%', '+8.48%'], ['Volatility', '15.2%', '13.9%', '+1.3%'], ['Max DD', '-8.5%', '-10.2%', '+1.7%'], ['Sharpe', '1.42', '0.98', '+0.44']),
  'Attribution Analysis': table(['Strategy', 'Grade', 'Trades', 'Win Rate', 'P&L'], ['MKT_Strategy_1', 'A', 48, '74%', '+₹1,21,150'], ['MKT_Strategy_1', 'B', 26, '62%', '+₹41,150'], ['MKT_Strategy_2', 'A', 24, '69%', '+₹64,300'], ['MKT_Strategy_2', 'B', 18, '61%', '+₹37,050'], ['MKT_Strategy_2', 'C', 11, '36%', '-₹15,800']),
}
export const RISK_TABLES = {
  'VaR Analysis': table(['Confidence', '1 Day', '5 Days', '10 Days', 'Limit', 'Status'], ['95%', '-₹22,950', '-₹51,300', '-₹72,600', '₹35,000', 'OK'], ['99%', '-₹32,450', '-₹72,550', '-₹1,02,600', '₹35,000', 'Warning']),
  'Stress Testing': table(['Scenario', 'Market Move', 'Portfolio Impact', 'P&L', 'Status'], ['Sharp fall', '-10%', '-8.5%', '-₹1,06,050', 'Warning'], ['Volatility spike', '-5%', '-4.3%', '-₹53,650', 'OK'], ['Rally', '+5%', '+4.2%', '+₹52,400', 'OK']),
  'Position Limits': table(['Symbol', 'Position', 'Limit', 'Used', 'Status'], ['BANKNIFTY', 25, 30, '83%', 'Warning'], ['NIFTY', 50, 100, '50%', 'OK'], ['FINNIFTY', 75, 120, '63%', 'OK']),
  'Loss Limits': table(['Period', 'Loss', 'Limit', 'Used', 'Status'], ['Daily', '₹12,450', '₹50,000', '25%', 'OK'], ['Weekly', '₹38,200', '₹1,50,000', '25%', 'OK'], ['Monthly', '₹64,900', '₹3,00,000', '22%', 'OK']),
  'Exposure Limits': table(['Exposure', 'Current', 'Limit', 'Status'], ['Gross', '82.7%', '85%', 'Warning'], ['Net', '41.3%', '60%', 'OK'], ['Single sector', '45%', '60%', 'OK']),
  'Correlation Limits': table(['Pair', 'Correlation', 'Limit', 'Status'], ['NIFTY / BNF', '0.78', '0.90', 'OK'], ['BNF / FIN', '0.85', '0.90', 'Warning'], ['NIFTY / FIN', '0.72', '0.90', 'OK']),
  'Risk Parameters': table(['Parameter', 'Value'], ['VaR confidence', '99%'], ['VaR horizon', '1 day'], ['Lookback', '250 days'], ['Daily loss limit', '₹50,000']),
  Alerts: table(['Time', 'Alert', 'Details', 'Status'], ['12:31:04', 'VaR Threshold', '99% VaR approaching limit', 'Warning'], ['11:20:41', 'Position Concentration', 'BANKNIFTY position exceeds 25%', 'Warning'], ['09:15:00', 'Daily check', 'All limits read', 'OK']),
}
export const REPORT_TABLES = {
  Templates: table(['Template', 'Type', 'Last Used', 'Status'], ['Monthly Performance', 'Performance', '2024-12-31', 'Active'], ['Weekly Risk', 'Risk', '2024-12-30', 'Active'], ['Grade Attribution', 'Attribution', '2024-12-29', 'Active']),
  Scheduling: table(['Report', 'Frequency', 'Next Run', 'Status'], ['Daily Trading Summary', 'Daily', '18:00', 'Active'], ['Risk Analysis', 'Weekly', 'Monday 18:00', 'Active'], ['Performance Report', 'Monthly', 'Last day 23:59', 'Active']),
  Distribution: table(['List', 'Reports', 'Format', 'Status'], ['Risk team', 'Risk Analysis', 'PDF', 'Active'], ['Management', 'Performance Report', 'PDF', 'Active'], ['Trading desk', 'Daily Trading Summary', 'CSV', 'Paused']),
}
