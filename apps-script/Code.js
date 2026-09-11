/**
 * StorePulse daily digest (Google Apps Script, bound to the reporting spreadsheet).
 *
 * The Python pipeline writes the "Summary" and "Reconciliation" tabs. This script turns
 * them into a short plain-English email each morning, so nobody has to open the sheet
 * to know whether yesterday looked normal or whether something needs attention.
 */

var SUMMARY_SHEET = 'Summary';
var ISSUES_SHEET = 'Reconciliation';

function onOpen() {
    SpreadsheetApp.getUi()
        .createMenu('StorePulse')
        .addItem('Send digest now', 'sendDailyDigest')
        .addItem('Schedule daily digest (7am)', 'installDailyTrigger')
        .addToUi();
}

function sendDailyDigest() {
    var book = SpreadsheetApp.getActiveSpreadsheet();
    var recipients = PropertiesService.getScriptProperties().getProperty('DIGEST_RECIPIENTS');
    if (!recipients) {
        throw new Error('Set the DIGEST_RECIPIENTS script property (comma-separated emails) first.');
    }

    var digest = buildDigest(
        readTable_(book.getSheetByName(SUMMARY_SHEET)),
        readTable_(book.getSheetByName(ISSUES_SHEET)),
        book.getUrl()
    );
    MailApp.sendEmail({ to: recipients, subject: digest.subject, body: digest.body });
    return digest;
}

/** Replaces any existing digest trigger, so running this twice never sends two emails. */
function installDailyTrigger() {
    ScriptApp.getProjectTriggers()
        .filter(function (t) { return t.getHandlerFunction() === 'sendDailyDigest'; })
        .forEach(function (t) { ScriptApp.deleteTrigger(t); });
    ScriptApp.newTrigger('sendDailyDigest').timeBased().everyDays(1).atHour(7).create();
}

/** Header row + data rows -> array of objects keyed by header. Blank rows are skipped. */
function readTable_(sheet) {
    if (!sheet) return [];
    var values = sheet.getDataRange().getValues();
    if (values.length < 2) return [];
    var header = values[0].map(function (h) { return String(h).trim(); });
    return values.slice(1)
        .filter(function (row) { return row.some(function (cell) { return cell !== '' && cell !== null; }); })
        .map(function (row) {
            var record = {};
            header.forEach(function (key, i) { record[key] = row[i]; });
            return record;
        });
}

/**
 * Pure function (no Apps Script services), so it can be unit tested in Node.
 * summary: [{metric, label, value, previous, change_pct, format}]
 * issues:  [{check, severity, reference, summary}]
 */
function buildDigest(summary, issues, sheetUrl) {
    var byMetric = {};
    summary.forEach(function (row) { byMetric[row.metric] = row; });

    var asOf = byMetric.as_of ? String(byMetric.as_of.value) : '';
    var high = issues.filter(function (i) { return i.severity === 'high'; });
    var medium = issues.filter(function (i) { return i.severity === 'medium'; });

    var lines = ['StorePulse daily digest' + (asOf ? ' for ' + asOf : ''), ''];

    summary
        .filter(function (row) { return row.metric !== 'as_of'; })
        .forEach(function (row) {
            lines.push('• ' + row.label + ': ' + formatValue_(row.value, row.format) + describeChange_(row.change_pct));
        });

    lines.push('');
    if (!high.length && !medium.length) {
        lines.push('✅ Shopify, Recharge and Klaviyo agree. No data issues need attention.');
    } else {
        lines.push('Data issues: ' + high.length + ' high priority, ' + medium.length + ' medium.');
        high.slice(0, 5).forEach(function (issue) { lines.push('  ⚠️ ' + issue.summary); });
        if (high.length > 5) lines.push('  …and ' + (high.length - 5) + ' more on the Reconciliation tab.');
    }
    if (sheetUrl) lines.push('', 'Open the sheet: ' + sheetUrl);

    return {
        subject: high.length
            ? '⚠️ StorePulse: ' + high.length + ' high-priority data issue' + (high.length === 1 ? '' : 's')
            : 'StorePulse daily digest' + (asOf ? ' · ' + asOf : ''),
        body: lines.join('\n'),
    };
}

function formatValue_(value, format) {
    var number = Number(value);
    if (format === 'money') return '$' + number.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    if (format === 'percent') return number.toFixed(1) + '%';
    if (format === 'count') return number.toLocaleString('en-US');
    return String(value);
}

function describeChange_(change) {
    if (change === '' || change === null || change === undefined || isNaN(Number(change))) return '';
    var n = Number(change);
    if (n === 0) return ' (flat)';
    return ' (' + (n > 0 ? '▲ ' : '▼ ') + Math.abs(n).toFixed(1) + '% vs previous period)';
}

/**
 * Custom sheet formula: =PCT_CHANGE(current, previous) -> 0.042 for +4.2%.
 * @customfunction
 */
function PCT_CHANGE(current, previous) {
    if (typeof current !== 'number' || typeof previous !== 'number' || previous === 0) return '';
    return (current - previous) / previous;
}
