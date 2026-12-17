<?php
// Snezna laboratorija Rajac: podaci za stranicu iz ~/snezna-laboratorija/javno.
declare(strict_types=1);
$j = dirname((string)($_SERVER['DOCUMENT_ROOT'] ?? '')) . '/snezna-laboratorija/javno/';
if (is_file(__DIR__ . '/stranica-koren.php')) { $j = rtrim((string)(require __DIR__ . '/stranica-koren.php'), '/') . '/'; }
function kraj(int $k, string $p): void {
    http_response_code($k);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    echo json_encode(['greska' => $p]);
    exit;
}
function proveren(string $p): ?string {
    if (!is_file($p) || !is_file($p . '.sha256')) { return null; }
    $o = strtolower(trim(explode(' ', (string)file_get_contents($p . '.sha256'))[0]));
    return hash_equals($o, (string)hash_file('sha256', $p)) ? $o : null;
}
function posalji(string $s, string $tip, string $kes): void {
    header('Content-Type: ' . $tip);
    header('X-Content-Type-Options: nosniff');
    header('Cache-Control: ' . $kes);
    header('Content-Length: ' . strlen($s));
    echo $s;
    exit;
}
$f = (string)($_GET['f'] ?? '');
$k = (string)($_GET['k'] ?? '');
$imena = ['stanje' => 'stranica-stanje.json', 'operativno' => 'stranica-operativno.json', 'karte' => 'stranica-karte.json'];
if (isset($imena[$f])) {
    $p = $j . $imena[$f];
    if (proveren($p) !== null) { posalji((string)file_get_contents($p), 'application/json; charset=utf-8', 'no-cache'); }
    if ($f === 'stanje' && is_file(__DIR__ . '/stanje.json')) {
        posalji((string)file_get_contents(__DIR__ . '/stanje.json'), 'application/json; charset=utf-8', 'no-cache');
    }
    kraj(404, 'nema podataka');
}
// Sentinel-2 L2A слојеви 3Д атласа (s2_atlas.py): каталог и PNG по SHA-256 садржаја.
if ($f === 's2') {
    $p = $j . 's2-katalog.json';
    if (proveren($p) !== null) { posalji((string)file_get_contents($p), 'application/json; charset=utf-8', 'no-cache'); }
    kraj(404, 'nema S2 kataloga');
}
$s2 = (string)($_GET['s2'] ?? '');
if ($s2 !== '') {
    if (!preg_match('/\A[0-9a-f]{64}\z/', $s2)) { kraj(404, 'nepoznato'); }
    $p = $j . 's2-' . $s2 . '.png';
    if (proveren($p) === $s2) { posalji((string)file_get_contents($p), 'image/png', 'public, max-age=86400'); }
    kraj(404, 'nema S2 sloja');
}
if (!preg_match('/\A([0-9a-f]{64})-(raw|qa1)\z/', $k, $m)) { kraj(404, 'nepoznato'); }
$p = $j . 'stranica-karte.json';
if (proveren($p) === null) { kraj(404, 'nema kataloga'); }
$sloj = null;
foreach ((json_decode((string)file_get_contents($p), true)['entries'] ?? []) as $e) {
    if (($e['revision_sha256'] ?? '') === $m[1]) { $sloj = (string)($e['layers'][$m[2]]['sloj'] ?? ''); break; }
}
if (!$sloj || !preg_match('/\Asloj-(\d{4})-(\d{2})-\d{2}-(FSC|GFSC)-(T\d{6}-S2[A-D]|P7D)-V\d{3}-[0-9a-f]{8}-(raw|qa1)\.png\z/', $sloj, $s)) {
    kraj(404, 'nema sloja');
}
if (proveren($j . $sloj) !== null) { posalji((string)file_get_contents($j . $sloj), 'image/png', 'public, max-age=86400'); }
$g = (int)$s[1];
$g = (int)$s[2] >= 9 ? $g : $g - 1;
$zip = dirname(rtrim($j, '/')) . '/atlas/atlas-' . $g . '-' . ($g + 1) . '.zip';
if (proveren($zip) !== null && class_exists('ZipArchive')) {
    $z = new ZipArchive();
    $b = $z->open($zip, ZipArchive::RDONLY) === true ? $z->getFromName($sloj) : false;
    if (is_string($b) && strncmp($b, "\x89PNG", 4) === 0) { posalji($b, 'image/png', 'public, max-age=86400'); }
}
kraj(404, 'sloj nije na serveru');
