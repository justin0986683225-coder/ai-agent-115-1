// ETF 教練互動紀錄：貼到 Google Sheet 的「擴充功能 → Apps Script」，部署成網頁應用程式。
// 網頁每回答一題，就送一筆資料到這裡，寫進名為 log 的工作表。
// 必須先在「專案設定 → 指令碼屬性」新增 TOKEN，值要跟網頁的 SHEET_TOKEN 一樣。

const HEADERS = ["時間", "對話編號", "模型", "問題", "回答", "工具", "護欄擋下", "錯誤", "token", "秒數", "自備金鑰"];

function doPost(e) {
  let data;
  try {
    data = JSON.parse(e.postData.contents);
  } catch (err) {
    return reply({ ok: false, error: "bad json" });
  }
  const token = PropertiesService.getScriptProperties().getProperty("TOKEN");
  if (!token || data.token !== token) {
    return reply({ ok: false, error: "bad token" });
  }
  const book = SpreadsheetApp.getActiveSpreadsheet();
  const sheet = book.getSheetByName("log") || book.insertSheet("log");
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(HEADERS);
  }
  sheet.appendRow([data.time, data.session, data.model, safe(data.question), safe(data.answer),
                   safe(data.tools), data.blocked, safe(data.errors), data.tokens, data.seconds, data.own_key]);
  return reply({ ok: true });
}

// 使用者輸入的文字如果以 = + - @ 開頭，Sheet 會當成公式執行，前面加 ' 讓它保持純文字
function safe(value) {
  const text = value === undefined || value === null ? "" : String(value);
  return /^[=+\-@]/.test(text) ? "'" + text : text;
}

function reply(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
