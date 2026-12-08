#property strict
#property version   "2.00"
#property description "Local Exness MT5 XAUUSD monitor and restricted TradeGuardian execution bridge."

#include <Trade/Trade.mqh>

const string HEARTBEAT_URL = "http://127.0.0.1:8000/mt5/heartbeat";
const string NEXT_JOB_URL = "http://127.0.0.1:8000/mt5/execution-jobs/next";
const string NEXT_CLOSE_JOB_URL = "http://127.0.0.1:8000/mt5/position-close-jobs/next";
const string REQUIRED_SYMBOL = "XAUUSD";
const double REQUIRED_STOP_LOSS_PIPS = 100.0;
const double STOP_LOSS_PRICE_DISTANCE = 10.0;
input string GoldSymbolOverride = "";
input int ExecutionPollIntervalMs = 350;
input int WebRequestTimeoutMs = 1200;
const int HEARTBEAT_SECONDS = 5;

ulong last_heartbeat_tick = 0;
datetime last_send_time = 0;
int last_http_status = 0;
string last_result_message = "Waiting for first heartbeat";
string last_execution_message = "Execution bridge idle";
double latest_xauusd_bid = 0.0;
double latest_xauusd_ask = 0.0;
string latest_xauusd_symbol = "";
bool latest_quote_available = false;
long latest_quote_age_ms = -1;
double latest_daily_pnl = 0.0;
int latest_open_positions = 0;
bool latest_risk_data_available = false;
string latest_trading_day = "unavailable";
string latest_risk_day_basis = "UTC_FALLBACK";
CTrade trade;


int ClampedExecutionPollInterval()
  {
   if(ExecutionPollIntervalMs < 100)
      return(100);
   if(ExecutionPollIntervalMs > 5000)
      return(5000);
   return(ExecutionPollIntervalMs);
  }


int OnInit()
  {
   int timer_ms = ClampedExecutionPollInterval();
   EventSetMillisecondTimer(timer_ms);
   SendHeartbeat();
   last_heartbeat_tick = GetTickCount64();
   return(INIT_SUCCEEDED);
  }


void OnDeinit(const int reason)
  {
   EventKillTimer();
   Comment("");
  }


void OnTimer()
  {
   ulong now_tick = GetTickCount64();
   if(now_tick - last_heartbeat_tick >= (ulong)(HEARTBEAT_SECONDS * 1000))
     {
      SendHeartbeat();
      last_heartbeat_tick = GetTickCount64();
     }
   PollExecutionJob();
   PollPositionCloseJob();
  }


string JsonEscape(string value)
  {
   StringReplace(value, "\\", "\\\\");
   StringReplace(value, "\"", "\\\"");
   StringReplace(value, "\r", "\\r");
   StringReplace(value, "\n", "\\n");
   return(value);
  }


string JsonBool(const bool value)
  {
   return(value ? "true" : "false");
  }


string AccountModeName(const long mode)
  {
   if(mode == ACCOUNT_TRADE_MODE_DEMO)
      return("DEMO");
   if(mode == ACCOUNT_TRADE_MODE_CONTEST)
      return("CONTEST");
   if(mode == ACCOUNT_TRADE_MODE_REAL)
      return("REAL");
   return("UNKNOWN");
  }


bool IsExnessServer(const string account_server)
  {
   string normalized_server = account_server;
   StringToLower(normalized_server);
   return(StringFind(normalized_server, "exness") == 0);
  }


bool IsSupportedExnessAccount(const long mode, const string account_server)
  {
   return((mode == ACCOUNT_TRADE_MODE_DEMO || mode == ACCOUNT_TRADE_MODE_REAL)
          && IsExnessServer(account_server));
  }


bool IsUsableXauusdSymbol(const string symbol)
  {
   if(symbol == "")
      return(false);
   string normalized_symbol = symbol;
   StringToUpper(normalized_symbol);
   bool name_matches = (StringFind(normalized_symbol, "XAUUSD") == 0);
   bool custom_symbol = false;
   if(!SymbolExist(symbol, custom_symbol) || custom_symbol)
      return(false);
   string base_currency = SymbolInfoString(symbol, SYMBOL_CURRENCY_BASE);
   string profit_currency = SymbolInfoString(symbol, SYMBOL_CURRENCY_PROFIT);
   StringToUpper(base_currency);
   StringToUpper(profit_currency);
   bool currency_matches = ((base_currency == "XAU" || base_currency == "XAUUSD")
                            && profit_currency == "USD");
   if(!name_matches && !currency_matches)
      return(false);
   if(name_matches && profit_currency != "" && profit_currency != "USD")
      return(false);
   return(SymbolSelect(symbol, true));
  }


bool IsValidPositionSymbol(const string symbol)
  {
   if(symbol == "" || StringLen(symbol) > 32)
      return(false);
   for(int i = 0; i < StringLen(symbol); i++)
     {
      ushort character = StringGetCharacter(symbol, i);
      bool allowed = ((character >= 'A' && character <= 'Z')
                      || (character >= 'a' && character <= 'z')
                      || (character >= '0' && character <= '9')
                      || character == '.' || character == '_' || character == '-' || character == '#');
      if(!allowed)
         return(false);
     }
   bool custom_symbol = false;
   return(SymbolExist(symbol, custom_symbol) && !custom_symbol);
  }


string FindXauusdSymbol()
  {
   if(GoldSymbolOverride != "" && IsUsableXauusdSymbol(GoldSymbolOverride))
      return(GoldSymbolOverride);
   if(IsUsableXauusdSymbol(_Symbol))
      return(_Symbol);
   if(IsUsableXauusdSymbol(REQUIRED_SYMBOL))
      return(REQUIRED_SYMBOL);
   int symbol_count = SymbolsTotal(false);
   for(int i = 0; i < symbol_count; i++)
     {
      string candidate = SymbolName(i, false);
      if(IsUsableXauusdSymbol(candidate))
         return(candidate);
     }
   return("");
  }


bool PostJson(const string url, const string payload, int &http_status, string &response)
  {
   char request_data[];
   int copied = StringToCharArray(payload, request_data, 0, WHOLE_ARRAY, CP_UTF8);
   if(copied <= 1)
      return(false);
   ArrayResize(request_data, copied - 1);
   char response_data[];
   string response_headers;
   string headers = "Content-Type: application/json\r\n";
   ResetLastError();
   int timeout_ms = WebRequestTimeoutMs;
   if(timeout_ms < 250)
      timeout_ms = 250;
   if(timeout_ms > 5000)
      timeout_ms = 5000;
   http_status = WebRequest("POST", url, headers, timeout_ms, request_data, response_data, response_headers);
   if(http_status == -1)
     {
      response = "";
      return(false);
     }
   response = CharArrayToString(response_data, 0, WHOLE_ARRAY, CP_UTF8);
   return(true);
  }


bool JsonStringValue(const string json, const string key, string &value)
  {
   string marker = "\"" + key + "\":";
   int position = StringFind(json, marker);
   if(position < 0)
      return(false);
   position += StringLen(marker);
   while(position < StringLen(json) && StringGetCharacter(json, position) == ' ')
      position++;
   if(position >= StringLen(json) || StringGetCharacter(json, position) != '"')
      return(false);
   int end = StringFind(json, "\"", position + 1);
   if(end < 0)
      return(false);
   value = StringSubstr(json, position + 1, end - position - 1);
   return(true);
  }


bool JsonNumberValue(const string json, const string key, double &value)
  {
   string marker = "\"" + key + "\":";
   int position = StringFind(json, marker);
   if(position < 0)
      return(false);
   position += StringLen(marker);
   while(position < StringLen(json) && StringGetCharacter(json, position) == ' ')
      position++;
   if(position >= StringLen(json) || StringSubstr(json, position, 4) == "null")
      return(false);
   if(StringGetCharacter(json, position) == '"')
     {
      int quoted_end = StringFind(json, "\"", position + 1);
      if(quoted_end < 0)
         return(false);
      value = StringToDouble(StringSubstr(json, position + 1, quoted_end - position - 1));
      return(MathIsValidNumber(value));
     }
   int end = position;
   while(end < StringLen(json))
     {
      ushort character = StringGetCharacter(json, end);
      if(character == ',' || character == '}' || character == ' ')
         break;
      end++;
     }
   if(end == position)
      return(false);
   value = StringToDouble(StringSubstr(json, position, end - position));
   return(MathIsValidNumber(value));
  }


bool JsonLongValue(const string json, const string key, long &value)
  {
   string marker = "\"" + key + "\":";
   int position = StringFind(json, marker);
   if(position < 0)
      return(false);
   position += StringLen(marker);
   while(position < StringLen(json) && StringGetCharacter(json, position) == ' ')
      position++;
   int end = position;
   while(end < StringLen(json))
     {
      ushort character = StringGetCharacter(json, end);
      if(character == ',' || character == '}' || character == ' ')
         break;
      end++;
     }
   if(end == position)
      return(false);
   value = StringToInteger(StringSubstr(json, position, end - position));
   return(value > 0);
  }


string ExecutionIdText(const long execution_id)
  {
   return(StringFormat("%I64d", execution_id));
  }


string IsoDate(const datetime value)
  {
   MqlDateTime parts;
   TimeToStruct(value, parts);
   return(StringFormat("%04d-%02d-%02d", parts.year, parts.mon, parts.day));
  }


bool IsRiskDealType(const long deal_type)
  {
   return(deal_type == DEAL_TYPE_BUY
          || deal_type == DEAL_TYPE_SELL
          || deal_type == DEAL_TYPE_CHARGE
          || deal_type == DEAL_TYPE_CORRECTION
          || deal_type == DEAL_TYPE_COMMISSION
          || deal_type == DEAL_TYPE_COMMISSION_DAILY
          || deal_type == DEAL_TYPE_COMMISSION_MONTHLY
          || deal_type == DEAL_TYPE_COMMISSION_AGENT_DAILY
          || deal_type == DEAL_TYPE_COMMISSION_AGENT_MONTHLY
          || deal_type == DEAL_TYPE_INTEREST
          || deal_type == DEAL_TAX);
  }


bool ReadRiskMetrics(const datetime risk_time, double &realized_pnl, double &floating_pnl, int &open_positions)
  {
   MqlDateTime parts;
   TimeToStruct(risk_time, parts);
   parts.hour = 0;
   parts.min = 0;
   parts.sec = 0;
   datetime trading_day_start = StructToTime(parts);
   if(trading_day_start <= 0 || !HistorySelect(trading_day_start, risk_time))
      return(false);

   realized_pnl = 0.0;
   int deal_count = HistoryDealsTotal();
   for(int i = 0; i < deal_count; i++)
     {
      ulong deal_ticket = HistoryDealGetTicket(i);
      if(deal_ticket == 0)
         return(false);
      long deal_type = HistoryDealGetInteger(deal_ticket, DEAL_TYPE);
      if(!IsRiskDealType(deal_type))
         continue;
      realized_pnl += HistoryDealGetDouble(deal_ticket, DEAL_PROFIT)
                      + HistoryDealGetDouble(deal_ticket, DEAL_SWAP)
                      + HistoryDealGetDouble(deal_ticket, DEAL_COMMISSION)
                      + HistoryDealGetDouble(deal_ticket, DEAL_FEE);
     }

   floating_pnl = 0.0;
   open_positions = PositionsTotal();
   for(int i = 0; i < open_positions; i++)
     {
      ulong position_ticket = PositionGetTicket(i);
      if(position_ticket == 0)
         return(false);
      floating_pnl += PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
     }
   realized_pnl = NormalizeDouble(realized_pnl, 2);
   floating_pnl = NormalizeDouble(floating_pnl, 2);
   return(MathIsValidNumber(realized_pnl) && MathIsValidNumber(floating_pnl));
  }


bool PositionCommissionFromDeals(const ulong position_id, double &commission)
  {
   commission = 0.0;
   if(position_id == 0 || !HistorySelectByPosition(position_id))
      return(false);
   int deals_total = HistoryDealsTotal();
   for(int i = 0; i < deals_total; i++)
     {
      ulong deal_ticket = HistoryDealGetTicket(i);
      if(deal_ticket == 0)
         return(false);
      commission += HistoryDealGetDouble(deal_ticket, DEAL_COMMISSION);
     }
   return(MathIsValidNumber(commission));
  }


string SerializeOpenGoldPositions()
  {
   string result = "[";
   bool first = true;
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      string symbol = PositionGetString(POSITION_SYMBOL);
      if(!IsUsableXauusdSymbol(symbol))
         continue;
      long type = PositionGetInteger(POSITION_TYPE);
      string direction = (type == POSITION_TYPE_BUY ? "BUY" : "SELL");
      double volume = PositionGetDouble(POSITION_VOLUME);
      double entry_price = PositionGetDouble(POSITION_PRICE_OPEN);
      double stop_loss_price = PositionGetDouble(POSITION_SL);
      double take_profit_price = PositionGetDouble(POSITION_TP);
      ulong position_id = (ulong)PositionGetInteger(POSITION_IDENTIFIER);
      double floating_profit = PositionGetDouble(POSITION_PROFIT);
      double swap = PositionGetDouble(POSITION_SWAP);
      double commission = 0.0;
      if(!PositionCommissionFromDeals(position_id, commission))
         continue;
      double net_pnl = floating_profit + swap + commission;
      string stop_loss_json = (stop_loss_price > 0.0
                               ? DoubleToString(stop_loss_price, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS))
                               : "null");
      string take_profit_json = (take_profit_price > 0.0
                                 ? DoubleToString(take_profit_price, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS))
                                 : "null");
      if(volume <= 0.0 || entry_price <= 0.0 || !MathIsValidNumber(net_pnl))
         continue;
      if(!first)
         result += ",";
      result += "{\"ticket\":\"" + StringFormat("%I64u", ticket) + "\","
                + "\"symbol\":\"" + JsonEscape(symbol) + "\","
                + "\"direction\":\"" + direction + "\","
                + "\"volume\":" + DoubleToString(volume, 2) + ","
                + "\"entry_price\":" + DoubleToString(entry_price, (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS)) + ","
                + "\"stop_loss_price\":" + stop_loss_json + ","
                + "\"take_profit_price\":" + take_profit_json + ","
                + "\"net_pnl\":" + DoubleToString(net_pnl, 2) + "}";
      first = false;
     }
   return(result + "]");
  }


string SerializeAccountPositions()
  {
   string result = "[";
   bool first = true;
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      string symbol = PositionGetString(POSITION_SYMBOL);
      if(!IsValidPositionSymbol(symbol))
         continue;
      if(!first)
         result += ",";
      result += "{\"ticket\":\"" + StringFormat("%I64u", ticket) + "\","
                + "\"symbol\":\"" + JsonEscape(symbol) + "\"}";
      first = false;
     }
   return(result + "]");
  }


void SendHeartbeat()
  {
   string account_server = AccountInfoString(ACCOUNT_SERVER);
   string account_currency = AccountInfoString(ACCOUNT_CURRENCY);
   long account_trade_mode = AccountInfoInteger(ACCOUNT_TRADE_MODE);
   string account_mode = AccountModeName(account_trade_mode);
   bool is_demo = (account_trade_mode == ACCOUNT_TRADE_MODE_DEMO);
   bool terminal_connected = (TerminalInfoInteger(TERMINAL_CONNECTED) != 0);
   datetime broker_now = TimeTradeServer();
   string risk_day_basis = "BROKER_SERVER";
   if(broker_now <= 0)
     {
      broker_now = TimeGMT();
      risk_day_basis = "UTC_FALLBACK";
     }
   string broker_trading_day = (broker_now > 0 ? IsoDate(broker_now) : "");
   string risk_day_basis_json = (broker_now > 0 ? "\"" + risk_day_basis + "\"" : "null");
   double daily_realized_pnl = 0.0;
   double open_floating_pnl = 0.0;
   int open_positions = PositionsTotal();
   bool risk_data_available = (broker_now > 0 && ReadRiskMetrics(broker_now, daily_realized_pnl, open_floating_pnl, open_positions));
   double daily_pnl = daily_realized_pnl + open_floating_pnl;
   latest_daily_pnl = daily_pnl;
   latest_open_positions = open_positions;
   latest_risk_data_available = risk_data_available;
   latest_trading_day = (broker_trading_day == "" ? "unavailable" : broker_trading_day);
   latest_risk_day_basis = risk_day_basis;

   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   if(!MathIsValidNumber(balance) || !MathIsValidNumber(equity) || balance < 0.0 || equity < 0.0)
     {
      last_result_message = "Account values are unavailable; heartbeat not sent";
      UpdateChartComment(is_demo, account_server, terminal_connected);
      return;
     }

   latest_xauusd_symbol = FindXauusdSymbol();
   bool xauusd_available = (latest_xauusd_symbol != "");
   MqlTick xauusd_tick;
   bool quote_available = (xauusd_available && SymbolInfoTick(latest_xauusd_symbol, xauusd_tick));
   long terminal_time_ms = ((long)TimeTradeServer()) * 1000;
   long quote_age_ms = (quote_available ? terminal_time_ms - xauusd_tick.time_msc : -1);
   quote_available = (quote_available && MathIsValidNumber(xauusd_tick.bid) && MathIsValidNumber(xauusd_tick.ask)
                      && xauusd_tick.bid > 0.0 && xauusd_tick.ask >= xauusd_tick.bid && xauusd_tick.time_msc > 0
                      && terminal_time_ms > 0 && quote_age_ms >= -1000 && quote_age_ms <= 604800000);
   if(quote_age_ms < 0 && quote_age_ms >= -1000)
      quote_age_ms = 0;
   latest_quote_available = quote_available;
   latest_xauusd_bid = (quote_available ? xauusd_tick.bid : 0.0);
   latest_xauusd_ask = (quote_available ? xauusd_tick.ask : 0.0);
   latest_quote_age_ms = (quote_available ? quote_age_ms : -1);

   bool valid_exness = (terminal_connected && IsSupportedExnessAccount(account_trade_mode, account_server)
                        && is_demo == (account_trade_mode == ACCOUNT_TRADE_MODE_DEMO));
   string payload = "{";
   payload += "\"account_server\":\"" + JsonEscape(account_server) + "\",";
   payload += "\"account_currency\":\"" + JsonEscape(account_currency) + "\",";
   payload += "\"balance\":" + DoubleToString(balance, 2) + ",";
   payload += "\"equity\":" + DoubleToString(equity, 2) + ",";
   payload += "\"is_demo\":" + JsonBool(is_demo) + ",";
   payload += "\"account_mode\":\"" + account_mode + "\",";
   payload += "\"stop_loss_pips\":" + IntegerToString((int)REQUIRED_STOP_LOSS_PIPS) + ",";
   payload += "\"terminal_connected\":" + JsonBool(terminal_connected) + ",";
   payload += "\"xauusd_available\":" + JsonBool(xauusd_available) + ",";
   payload += "\"xauusd_symbol\":" + (xauusd_available ? "\"" + JsonEscape(latest_xauusd_symbol) + "\"," : "null,");
   payload += "\"xauusd_bid\":" + (quote_available ? DoubleToString(xauusd_tick.bid, 5) : "null") + ",";
   payload += "\"xauusd_ask\":" + (quote_available ? DoubleToString(xauusd_tick.ask, 5) : "null") + ",";
   payload += "\"quote_time_ms\":" + (quote_available ? IntegerToString(xauusd_tick.time_msc) : "null") + ",";
   payload += "\"terminal_time_ms\":" + (quote_available ? IntegerToString(terminal_time_ms) : "null");
   payload += ",\"daily_realized_pnl\":" + (risk_data_available ? DoubleToString(daily_realized_pnl, 2) : "null") + ",";
   payload += "\"open_floating_pnl\":" + (risk_data_available ? DoubleToString(open_floating_pnl, 2) : "null") + ",";
   payload += "\"open_positions_count\":" + IntegerToString(open_positions) + ",";
   payload += "\"open_positions\":" + SerializeOpenGoldPositions() + ",";
   payload += "\"account_positions\":" + SerializeAccountPositions() + ",";
   payload += "\"broker_trading_day\":" + (broker_trading_day == "" ? "null" : "\"" + broker_trading_day + "\"") + ",";
   payload += "\"risk_day_basis\":" + risk_day_basis_json;
   payload += "}";

   string response;
   bool sent = PostJson(HEARTBEAT_URL, payload, last_http_status, response);
   last_send_time = TimeLocal();

   if(!sent)
     {
      int request_error = GetLastError();
      last_result_message = "WebRequest failed (" + IntegerToString(request_error) + "); check MT5 URL permissions";
     }
   else if(last_http_status == 202 && valid_exness)
     {
      last_result_message = "Exness account heartbeat accepted by local backend";
     }
   else
     {
      last_result_message = "Heartbeat rejected by backend (HTTP " + IntegerToString(last_http_status) + ")";
      if(StringLen(response) > 0)
         last_result_message += ": " + StringSubstr(response, 0, 180);
     }

   UpdateChartComment(is_demo, account_server, terminal_connected);
  }


bool ValidateExecutionLocally(const string symbol, const string direction, const double volume,
                              double &stop_loss_price, string &reason)
  {
   long account_mode = AccountInfoInteger(ACCOUNT_TRADE_MODE);
   string account_server = AccountInfoString(ACCOUNT_SERVER);
   if(!IsSupportedExnessAccount(account_mode, account_server))
     {
      reason = "Execution refused: Exness demo or real account not verified";
      return(false);
     }
   if(TerminalInfoInteger(TERMINAL_CONNECTED) == 0
      || TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) == 0
      || MQLInfoInteger(MQL_TRADE_ALLOWED) == 0
      || AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) == 0)
     {
      reason = "Execution refused: terminal or account trading permission is disabled";
      return(false);
     }
   if(symbol != REQUIRED_SYMBOL || (direction != "BUY" && direction != "SELL"))
     {
      reason = "Execution refused: only XAUUSD BUY or SELL market orders are allowed";
      return(false);
     }
   string broker_symbol = latest_xauusd_symbol;
   if(broker_symbol == "" || !IsUsableXauusdSymbol(broker_symbol))
     {
      reason = "Execution refused: an Exness XAUUSD symbol is unavailable";
      return(false);
     }

   long symbol_mode = SymbolInfoInteger(broker_symbol, SYMBOL_TRADE_MODE);
   if(symbol_mode == SYMBOL_TRADE_MODE_DISABLED || symbol_mode == SYMBOL_TRADE_MODE_CLOSEONLY
      || (direction == "BUY" && symbol_mode == SYMBOL_TRADE_MODE_SHORTONLY)
      || (direction == "SELL" && symbol_mode == SYMBOL_TRADE_MODE_LONGONLY))
     {
      reason = "Execution refused: current XAUUSD trading mode does not permit this direction";
      return(false);
     }

   double minimum_volume = SymbolInfoDouble(broker_symbol, SYMBOL_VOLUME_MIN);
   double maximum_volume = SymbolInfoDouble(broker_symbol, SYMBOL_VOLUME_MAX);
   double volume_step = SymbolInfoDouble(broker_symbol, SYMBOL_VOLUME_STEP);
   if(!MathIsValidNumber(volume) || volume < 0.01 || volume > 100.0
      || volume < minimum_volume || volume > maximum_volume || volume_step <= 0.0
      || MathAbs(MathRound(volume / volume_step) * volume_step - volume) > 0.000001)
     {
      reason = "Execution refused: approved lot size is not valid for this symbol";
      return(false);
     }

   MqlTick tick;
   long server_now_ms = ((long)TimeTradeServer()) * 1000;
   if(!SymbolInfoTick(broker_symbol, tick) || server_now_ms <= 0
      || tick.time_msc <= 0 || tick.bid <= 0.0 || tick.ask < tick.bid
      || tick.time_msc > server_now_ms + 1000 || server_now_ms - tick.time_msc > 15000)
     {
      reason = "Execution refused: XAUUSD quote is missing or stale";
      return(false);
     }

   double point_size = SymbolInfoDouble(broker_symbol, SYMBOL_POINT);
   double tick_size = SymbolInfoDouble(broker_symbol, SYMBOL_TRADE_TICK_SIZE);
   int digits = (int)SymbolInfoInteger(broker_symbol, SYMBOL_DIGITS);
   long stop_level_points = SymbolInfoInteger(broker_symbol, SYMBOL_TRADE_STOPS_LEVEL);
   double stop_distance = STOP_LOSS_PRICE_DISTANCE;
   double minimum_stop_distance = (double)stop_level_points * point_size;
   if(point_size <= 0.0 || tick_size <= 0.0 || stop_distance <= 0.0
      || stop_distance + point_size * 0.000001 < minimum_stop_distance)
     {
      reason = "Execution refused: broker minimum stop distance exceeds the fixed 100-pip XAUUSD stop";
      return(false);
     }

   double raw_stop = (direction == "BUY" ? tick.ask - stop_distance : tick.bid + stop_distance);
   double stop_ticks = raw_stop / tick_size;
   stop_loss_price = NormalizeDouble((direction == "BUY" ? MathFloor(stop_ticks + 0.000000001)
                                                           : MathCeil(stop_ticks - 0.000000001)) * tick_size,
                                     digits);
   double closing_side_distance = (direction == "BUY" ? tick.bid - stop_loss_price
                                                        : stop_loss_price - tick.ask);
   if(stop_loss_price <= 0.0 || closing_side_distance + point_size * 0.000001 < minimum_stop_distance)
     {
      reason = "Execution refused: fixed 100-pip XAUUSD stop cannot meet the broker's minimum stop distance";
      return(false);
     }
   return(true);
  }


bool ReportExecutionResult(const long execution_id, const string state, const ulong order_ticket,
                           const ulong deal_ticket, const double executed_volume, const double price,
                           const double stop_loss_price,
                           const uint retcode, const string rejection_reason)
  {
   string url = "http://127.0.0.1:8000/mt5/execution-jobs/"
                + ExecutionIdText(execution_id) + "/result";
   string order_json = (order_ticket > 0 ? StringFormat("%I64u", order_ticket) : "null");
   string deal_json = (deal_ticket > 0 ? StringFormat("%I64u", deal_ticket) : "null");
   string volume_json = (executed_volume > 0.0 ? DoubleToString(executed_volume, 2) : "null");
   string price_json = (price > 0.0 ? DoubleToString(price, 5) : "null");
   string stop_loss_json = (stop_loss_price > 0.0 ? DoubleToString(stop_loss_price, 5) : "null");
   string reason_json = (rejection_reason == "" ? "null" : "\"" + JsonEscape(rejection_reason) + "\"");
   string payload = "{\"state\":\"" + state + "\","
                    + "\"order_ticket\":" + order_json + ","
                    + "\"deal_ticket\":" + deal_json + ","
                    + "\"executed_volume\":" + volume_json + ","
                    + "\"execution_price\":" + price_json + ","
                    + "\"stop_loss_price\":" + stop_loss_json + ","
                    + "\"broker_retcode\":" + IntegerToString((int)retcode) + ","
                    + "\"rejection_reason\":" + reason_json + "}";
   int http_status = 0;
   string response;
   bool sent = PostJson(url, payload, http_status, response);
   if(!sent || http_status != 200)
     {
      last_execution_message = "Result report failed; backend will mark unresolved UNKNOWN";
      return(false);
     }
   last_execution_message = state + " execution #" + ExecutionIdText(execution_id);
   return(true);
  }


bool TicketInArray(const ulong ticket, const ulong &tickets[])
  {
   for(int i = 0; i < ArraySize(tickets); i++)
     {
      if(tickets[i] == ticket)
         return(true);
     }
   return(false);
  }


void ReconcileUnknown(const long execution_id, const double approved_volume)
  {
   string comment_tag = StringFormat("TG%I64d", execution_id);
   datetime server_now = TimeTradeServer();
   if(server_now <= 0 || !HistorySelect(server_now - 5184000, server_now))
     {
      last_execution_message = "UNKNOWN #" + ExecutionIdText(execution_id) + "; MT5 history unavailable, no retry";
      return;
     }

   ulong matching_orders[];
   int total_orders = HistoryOrdersTotal();
   for(int i = 0; i < total_orders; i++)
     {
      ulong ticket = HistoryOrderGetTicket(i);
      if(ticket > 0 && HistoryOrderGetString(ticket, ORDER_COMMENT) == comment_tag)
        {
         int size = ArraySize(matching_orders);
         ArrayResize(matching_orders, size + 1);
         matching_orders[size] = ticket;
        }
     }

   double total_volume = 0.0;
   double weighted_price = 0.0;
   double last_stop_loss_price = 0.0;
   ulong last_order_ticket = 0;
   ulong last_deal_ticket = 0;
   int total_deals = HistoryDealsTotal();
   for(int i = 0; i < total_deals; i++)
     {
      ulong deal = HistoryDealGetTicket(i);
      if(deal == 0)
         continue;
      ulong order = (ulong)HistoryDealGetInteger(deal, DEAL_ORDER);
      bool matched = (HistoryDealGetString(deal, DEAL_COMMENT) == comment_tag
                      || TicketInArray(order, matching_orders));
      if(!matched)
         continue;
      long type = HistoryDealGetInteger(deal, DEAL_TYPE);
      if(type != DEAL_TYPE_BUY && type != DEAL_TYPE_SELL)
         continue;
      double deal_volume = HistoryDealGetDouble(deal, DEAL_VOLUME);
      double deal_price = HistoryDealGetDouble(deal, DEAL_PRICE);
      if(deal_volume <= 0.0 || deal_price <= 0.0)
         continue;
      total_volume += deal_volume;
      weighted_price += deal_volume * deal_price;
      last_order_ticket = order;
      last_deal_ticket = deal;
      double historical_stop = HistoryOrderGetDouble(order, ORDER_SL);
      if(historical_stop > 0.0)
         last_stop_loss_price = historical_stop;
     }

   if(total_volume <= 0.0)
     {
      last_execution_message = "UNKNOWN #" + ExecutionIdText(execution_id) + "; no matching history yet, no retry";
      return;
     }
   if(total_volume > approved_volume + 0.000001)
     {
      last_execution_message = "UNKNOWN #" + ExecutionIdText(execution_id) + "; history volume mismatch, Manager review required";
      return;
     }
   if(last_stop_loss_price <= 0.0)
     {
      last_execution_message = "UNKNOWN #" + ExecutionIdText(execution_id) + "; history has no confirmed stop loss, Manager review required";
      return;
     }
   string state = (MathAbs(total_volume - approved_volume) <= 0.000001 ? "EXECUTED" : "PARTIALLY_EXECUTED");
   ReportExecutionResult(execution_id, state, last_order_ticket, last_deal_ticket, total_volume,
                         weighted_price / total_volume, last_stop_loss_price, 0, "");
  }


void PollExecutionJob()
  {
   int http_status = 0;
   string response;
   if(!PostJson(NEXT_JOB_URL, "{}", http_status, response) || http_status != 200)
     {
      last_execution_message = "Backend poll unavailable; no order sent";
      return;
     }
   if(StringFind(response, "\"job\":null") >= 0)
      return;

   long execution_id = 0;
   double volume = 0.0;
   string state;
   string symbol;
   string direction;
   if(!JsonLongValue(response, "execution_id", execution_id)
      || !JsonNumberValue(response, "lot_size", volume)
      || !JsonStringValue(response, "state", state)
      || !JsonStringValue(response, "symbol", symbol)
      || !JsonStringValue(response, "direction", direction))
     {
      last_execution_message = "Malformed backend job refused";
      return;
     }
   if(execution_id <= 0 || symbol != REQUIRED_SYMBOL || (direction != "BUY" && direction != "SELL"))
     {
      last_execution_message = "Invalid backend job refused";
      return;
     }
   if(state == "UNKNOWN")
     {
      ReconcileUnknown(execution_id, volume);
      return;
     }
   if(state != "EXECUTING")
     {
      last_execution_message = "Unexpected backend job state refused";
      return;
     }

   string authorize_url = "http://127.0.0.1:8000/mt5/execution-jobs/"
                          + ExecutionIdText(execution_id) + "/authorize";
   int authorize_status = 0;
   string authorization;
   if(!PostJson(authorize_url, "{}", authorize_status, authorization) || authorize_status != 200)
     {
      last_execution_message = "Final risk authorization unavailable; no order sent";
      return;
     }
   if(StringFind(authorization, "\"approved\":true") < 0)
     {
      last_execution_message = "Backend final risk check refused execution #" + ExecutionIdText(execution_id);
      return;
     }

   string reason = "";
   double stop_loss_price = 0.0;
   if(!ValidateExecutionLocally(symbol, direction, volume, stop_loss_price, reason))
     {
      ReportExecutionResult(execution_id, "REJECTED", 0, 0, 0.0, 0.0, 0.0, 0, reason);
      return;
     }
   last_execution_message = "Submitting fixed 100-pip ($10.00 price move) stop at "
                            + DoubleToString(stop_loss_price, (int)SymbolInfoInteger(latest_xauusd_symbol, SYMBOL_DIGITS));

   string comment_tag = StringFormat("TG%I64d", execution_id);
   trade.SetAsyncMode(false);
   trade.SetExpertMagicNumber(901203);
   ResetLastError();
   bool sent = (direction == "BUY"
                ? trade.Buy(volume, latest_xauusd_symbol, 0.0, stop_loss_price, 0.0, comment_tag)
                : trade.Sell(volume, latest_xauusd_symbol, 0.0, stop_loss_price, 0.0, comment_tag));
   uint retcode = trade.ResultRetcode();
   ulong order_ticket = trade.ResultOrder();
   ulong deal_ticket = trade.ResultDeal();
   double filled_volume = trade.ResultVolume();
   double fill_price = trade.ResultPrice();
   string broker_reason = trade.ResultRetcodeDescription();

   if((retcode == TRADE_RETCODE_DONE || retcode == TRADE_RETCODE_DONE_PARTIAL)
      && deal_ticket > 0 && filled_volume > 0.0 && fill_price > 0.0)
     {
      string execution_state = (MathAbs(filled_volume - volume) <= 0.000001
                                ? "EXECUTED" : "PARTIALLY_EXECUTED");
      ReportExecutionResult(execution_id, execution_state, order_ticket, deal_ticket,
                            filled_volume, fill_price, stop_loss_price, retcode, "");
      return;
     }

   if(retcode == TRADE_RETCODE_TIMEOUT || retcode == TRADE_RETCODE_CONNECTION
      || retcode == TRADE_RETCODE_PLACED || (sent && deal_ticket == 0))
     {
      ReportExecutionResult(execution_id, "UNKNOWN", order_ticket, deal_ticket, 0.0, 0.0, stop_loss_price,
                            retcode, "MT5 did not provide a definitive fill response; history reconciliation required.");
      last_execution_message = "UNKNOWN #" + ExecutionIdText(execution_id) + "; reconciliation required, no retry";
      return;
     }

   if(broker_reason == "")
      broker_reason = "MT5 refused the market order.";
   ReportExecutionResult(execution_id, (sent ? "REJECTED" : "FAILED"), order_ticket, deal_ticket,
                         0.0, 0.0, stop_loss_price, retcode, broker_reason);
  }


void PollPositionCloseJob()
  {
   int http_status = 0;
   string response;
   if(!PostJson(NEXT_CLOSE_JOB_URL, "{}", http_status, response) || http_status != 200)
      return;
   if(StringFind(response, "\"job\":null") >= 0)
      return;

   long command_id = 0;
   string ticket_text;
   string symbol;
   string action;
   double target_profit_usd = 0.0;
   if(!JsonLongValue(response, "command_id", command_id)
      || !JsonStringValue(response, "ticket", ticket_text)
      || !JsonStringValue(response, "symbol", symbol)
      || !JsonStringValue(response, "action", action)
      || (action == "SET_TP" && !JsonNumberValue(response, "target_profit_usd", target_profit_usd)))
      return;
   long ticket_value = StringToInteger(ticket_text);
   bool valid_position_symbol = (action == "CLOSE" ? IsValidPositionSymbol(symbol) : IsUsableXauusdSymbol(symbol));
   if(command_id <= 0 || ticket_value <= 0 || !valid_position_symbol
      || (action != "CLOSE" && action != "BREAK_EVEN" && action != "SET_TP")
      || (action == "SET_TP" && target_profit_usd <= 0.0))
      return;
   ulong ticket = (ulong)ticket_value;
   string result_state = "FAILED";
   string reason = "";
   if(!PositionSelectByTicket(ticket))
     {
      result_state = (action == "CLOSE" ? "EXECUTED" : "REJECTED");
      reason = (action == "CLOSE" ? "Position was already closed before MT5 processed the request."
                                   : "Position is no longer open; no position changes were made.");
     }
   else if(PositionGetString(POSITION_SYMBOL) != symbol)
     {
      result_state = "REJECTED";
      reason = "Position symbol changed; request refused.";
     }
   else if(action == "BREAK_EVEN")
     {
      long mode = AccountInfoInteger(ACCOUNT_TRADE_MODE);
      string server = AccountInfoString(ACCOUNT_SERVER);
      if(!IsSupportedExnessAccount(mode, server)
         || TerminalInfoInteger(TERMINAL_CONNECTED) == 0
         || TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) == 0
         || MQLInfoInteger(MQL_TRADE_ALLOWED) == 0
         || AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) == 0)
        {
         result_state = "REJECTED";
         reason = "Break-even refused: Exness account or terminal trading permission is unavailable.";
        }
      else
        {
         double entry_price = PositionGetDouble(POSITION_PRICE_OPEN);
         double current_sl = PositionGetDouble(POSITION_SL);
         double take_profit = PositionGetDouble(POSITION_TP);
         double tick_size = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE);
         double point_size = SymbolInfoDouble(symbol, SYMBOL_POINT);
         double bid = SymbolInfoDouble(symbol, SYMBOL_BID);
         double ask = SymbolInfoDouble(symbol, SYMBOL_ASK);
         long digits = SymbolInfoInteger(symbol, SYMBOL_DIGITS);
         long stop_points = SymbolInfoInteger(symbol, SYMBOL_TRADE_STOPS_LEVEL);
         long freeze_points = SymbolInfoInteger(symbol, SYMBOL_TRADE_FREEZE_LEVEL);
         ENUM_POSITION_TYPE position_type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
         double tolerance = (tick_size > 0.0 ? tick_size * 0.5 : 0.0);
         bool already_protected = (current_sl > 0.0 &&
                                   ((position_type == POSITION_TYPE_BUY && current_sl >= entry_price - tolerance)
                                    || (position_type == POSITION_TYPE_SELL && current_sl <= entry_price + tolerance)));
         if(entry_price <= 0.0 || tick_size <= 0.0 || point_size <= 0.0 || bid <= 0.0 || ask < bid)
           {
            result_state = "REJECTED";
            reason = "Break-even refused: valid position price or market quote is unavailable.";
           }
         else if(already_protected)
           {
            result_state = "EXECUTED";
            reason = "Existing stop-loss is already at or beyond break-even; it was left unchanged.";
           }
         else
           {
            double minimum_distance = (double)MathMax(stop_points, freeze_points) * point_size;
            double market_distance = (position_type == POSITION_TYPE_BUY ? bid - entry_price : entry_price - ask);
            if(market_distance + point_size * 0.000001 < minimum_distance)
              {
               result_state = "REJECTED";
               reason = "Break-even refused: entry price is inside the broker's minimum stop distance.";
              }
            else
              {
               trade.SetAsyncMode(false);
               ResetLastError();
               bool modified = trade.PositionModify(ticket, NormalizeDouble(entry_price, (int)digits), take_profit);
               uint modify_code = trade.ResultRetcode();
               if(modified && (modify_code == TRADE_RETCODE_DONE || modify_code == TRADE_RETCODE_NO_CHANGES))
                  result_state = "EXECUTED";
               else if(modify_code == TRADE_RETCODE_TIMEOUT || modify_code == TRADE_RETCODE_CONNECTION || modify_code == TRADE_RETCODE_PLACED)
                 {
                  result_state = "UNKNOWN";
                  reason = "MT5 break-even result is not definitive; check the position stop-loss before retrying.";
                 }
               else
                 {
                  result_state = "FAILED";
                  reason = trade.ResultRetcodeDescription();
                 }
              }
           }
        }
     }
   else if(action == "SET_TP")
     {
      long mode = AccountInfoInteger(ACCOUNT_TRADE_MODE);
      string server = AccountInfoString(ACCOUNT_SERVER);
      if(!IsSupportedExnessAccount(mode, server)
         || AccountInfoString(ACCOUNT_CURRENCY) != "USD"
         || TerminalInfoInteger(TERMINAL_CONNECTED) == 0
         || TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) == 0
         || MQLInfoInteger(MQL_TRADE_ALLOWED) == 0
         || AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) == 0)
        {
         result_state = "REJECTED";
         reason = "Dollar take-profit refused: a tradable Exness USD account is required.";
        }
      else
        {
         double volume = PositionGetDouble(POSITION_VOLUME);
         double entry_price = PositionGetDouble(POSITION_PRICE_OPEN);
         double current_sl = PositionGetDouble(POSITION_SL);
         double tick_size = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE);
         double point_size = SymbolInfoDouble(symbol, SYMBOL_POINT);
         int digits = (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS);
         long stop_points = SymbolInfoInteger(symbol, SYMBOL_TRADE_STOPS_LEVEL);
         long freeze_points = SymbolInfoInteger(symbol, SYMBOL_TRADE_FREEZE_LEVEL);
         ENUM_POSITION_TYPE position_type = (ENUM_POSITION_TYPE)PositionGetInteger(POSITION_TYPE);
         ENUM_ORDER_TYPE order_type = (position_type == POSITION_TYPE_BUY ? ORDER_TYPE_BUY : ORDER_TYPE_SELL);
         double unit_close_price = entry_price + (position_type == POSITION_TYPE_BUY ? 1.0 : -1.0);
         double profit_per_price_unit = 0.0;
         if(volume <= 0.0 || entry_price <= 0.0 || tick_size <= 0.0 || point_size <= 0.0
            || unit_close_price <= 0.0
            || !OrderCalcProfit(order_type, symbol, volume, entry_price, unit_close_price, profit_per_price_unit)
            || profit_per_price_unit <= 0.0)
           {
            result_state = "REJECTED";
            reason = "Dollar take-profit refused: MT5 could not calculate this position's USD value.";
           }
         else
           {
            double raw_target_price = entry_price + (position_type == POSITION_TYPE_BUY ? 1.0 : -1.0)
                                      * (target_profit_usd / profit_per_price_unit);
            double target_ticks = raw_target_price / tick_size;
            double target_price = NormalizeDouble((position_type == POSITION_TYPE_BUY
                                                    ? MathCeil(target_ticks - 0.000000001)
                                                    : MathFloor(target_ticks + 0.000000001)) * tick_size, digits);
            MqlTick market_tick;
            long server_now_ms = ((long)TimeTradeServer()) * 1000;
            bool quote_valid = (SymbolInfoTick(symbol, market_tick) && server_now_ms > 0
                                && market_tick.time_msc > 0 && server_now_ms - market_tick.time_msc <= 15000
                                && market_tick.time_msc <= server_now_ms + 1000
                                && market_tick.bid > 0.0 && market_tick.ask >= market_tick.bid);
            double minimum_distance = (double)MathMax(stop_points, freeze_points) * point_size;
            double market_distance = -1.0;
            if(quote_valid)
               market_distance = (position_type == POSITION_TYPE_BUY
                                  ? target_price - market_tick.bid
                                  : market_tick.ask - target_price);
            double projected_profit = 0.0;
            bool target_profit_valid = (target_price > 0.0
                                        && OrderCalcProfit(order_type, symbol, volume, entry_price, target_price, projected_profit)
                                        && projected_profit + 0.005 >= target_profit_usd);
            if(!quote_valid)
              {
               result_state = "REJECTED";
               reason = "Dollar take-profit refused: the current MT5 quote is stale or unavailable.";
              }
            else if(!target_profit_valid)
              {
               result_state = "REJECTED";
               reason = "Dollar take-profit refused: MT5 could not match the requested USD amount to a valid price.";
              }
            else if(market_distance + point_size * 0.000001 < minimum_distance)
              {
               result_state = "REJECTED";
               reason = "Dollar take-profit price is inside the broker's minimum stop distance or already reached.";
              }
            else
              {
               trade.SetAsyncMode(false);
               ResetLastError();
               bool modified = trade.PositionModify(ticket, current_sl, target_price);
               uint modify_code = trade.ResultRetcode();
               if(modified && (modify_code == TRADE_RETCODE_DONE || modify_code == TRADE_RETCODE_NO_CHANGES))
                 {
                  result_state = "EXECUTED";
                  reason = "Take-profit set near the requested gross USD profit; commission and swap may change net profit.";
                 }
               else if(modify_code == TRADE_RETCODE_TIMEOUT || modify_code == TRADE_RETCODE_CONNECTION || modify_code == TRADE_RETCODE_PLACED)
                 {
                  result_state = "UNKNOWN";
                  reason = "MT5 take-profit result is not definitive; check the position before retrying.";
                 }
               else
                 {
                  result_state = "FAILED";
                  reason = trade.ResultRetcodeDescription();
                 }
              }
           }
        }
     }
   else
     {
      long mode = AccountInfoInteger(ACCOUNT_TRADE_MODE);
      string server = AccountInfoString(ACCOUNT_SERVER);
      if(!IsSupportedExnessAccount(mode, server)
         || TerminalInfoInteger(TERMINAL_CONNECTED) == 0
         || TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) == 0
         || MQLInfoInteger(MQL_TRADE_ALLOWED) == 0
         || AccountInfoInteger(ACCOUNT_TRADE_ALLOWED) == 0)
        {
         result_state = "FAILED";
         reason = "Position close refused: Exness account or terminal trading permission is unavailable.";
        }
      else
        {
         trade.SetAsyncMode(false);
         ResetLastError();
         bool closed = trade.PositionClose(ticket);
         uint close_code = trade.ResultRetcode();
         if(closed && (close_code == TRADE_RETCODE_DONE || close_code == TRADE_RETCODE_DONE_PARTIAL))
            result_state = "EXECUTED";
         else if(close_code == TRADE_RETCODE_TIMEOUT || close_code == TRADE_RETCODE_CONNECTION || close_code == TRADE_RETCODE_PLACED)
           {
            result_state = "UNKNOWN";
            reason = "MT5 close result is not definitive; checking the live position before retrying.";
           }
         else
           {
            result_state = "FAILED";
            reason = trade.ResultRetcodeDescription();
           }
        }
     }

   string result_url = "http://127.0.0.1:8000/mt5/position-close-jobs/"
                       + ExecutionIdText(command_id) + "/result";
   string payload = "{\"state\":\"" + result_state + "\",\"reason\":\"" + JsonEscape(reason) + "\"}";
   int result_status = 0;
   string result_response;
   PostJson(result_url, payload, result_status, result_response);
  }


void UpdateChartComment(const bool is_demo, const string account_server, const bool terminal_connected)
  {
   long mode = AccountInfoInteger(ACCOUNT_TRADE_MODE);
   bool valid_exness = (terminal_connected && IsSupportedExnessAccount(mode, account_server)
                        && is_demo == (mode == ACCOUNT_TRADE_MODE_DEMO));
   string last_send = (last_send_time == 0 ? "Not sent" : TimeToString(last_send_time, TIME_DATE | TIME_SECONDS));
   string validation = (valid_exness ? "PASS - Exness MT5 account" : "REFUSED - not a connected Exness demo or real account");

   Comment("TradeGuardian localhost execution bridge\n",
           "Exness validation: ", validation, " | account mode: ", AccountModeName(mode), "\n",
           "Server: ", account_server, "\n",
           "Backend: ", last_result_message, "\n",
           "Last heartbeat attempt: ", last_send, "\n",
           "XAUUSD symbol: ", (latest_xauusd_symbol == "" ? "not found" : latest_xauusd_symbol), "\n",
           "XAUUSD quote: ", (latest_quote_available ? DoubleToString(latest_xauusd_bid, 5) + " / " + DoubleToString(latest_xauusd_ask, 5) : "unavailable"), "\n",
           "Quote age (MT5 server clock): ", (latest_quote_available ? IntegerToString(latest_quote_age_ms) + " ms" : "unavailable"), "\n",
           "Daily P/L: ", (latest_risk_data_available ? DoubleToString(latest_daily_pnl, 2) : "unavailable"), " | open positions: ", IntegerToString(latest_open_positions), "\n",
           "Risk day: ", latest_trading_day, " (", latest_risk_day_basis, ")\n",
           "Execution bridge: ", last_execution_message, "\n",
           "Poll interval: ", IntegerToString(ClampedExecutionPollInterval()), " ms");
  }
