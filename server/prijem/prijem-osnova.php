<?php
/*
 * RAJAC Snezna laboratorija: osnova prijema i provera potpisa (ukljucuje je index.php; spolja nedostupna).
 *
 * Svaki zahtev je potpisan (HMAC-SHA256) kljucem koji upravnik jednom upise
 * na server (podesi.php) i u GitHub Secrets (RAJAC_PRIJEM_KLJUC). Kljuc se nikad
 * ne salje preko mreze. Podaci se upisuju samo u privatnu fasciklu izvan
 * public_html (podrazumevano ~/snezna-laboratorija), samo u osam poznatih
 * podfascikli. Izvorni paketi se ne mogu obrisati ni prepisati.
 */
declare(strict_types=1);

header('X-Robots-Tag: noindex, nofollow');
header('Cache-Control: no-store');
header('X-Content-Type-Options: nosniff');

const VERZIJA = '1.0';
const FASCIKLE = ['dnevni-proizvodi', 'rezultati-ulaz', 'baza', 'backup', 'logovi', 'javno', 'istorijska-arhiva', 'atlas'];
const NEPROMENLJIVE = ['dnevni-proizvodi', 'rezultati-ulaz', 'istorijska-arhiva', 'atlas'];
const ODSTUPANJE_S = 300;
const DEO_MAX = 8388608;

$KOREN = dirname(__DIR__, 2) . '/snezna-laboratorija';
if (is_file(__DIR__ . '/podesavanje.php')) {
    require __DIR__ . '/podesavanje.php';   // samo putanja $KOREN, bez tajni
}

function odgovor(int $kod, array $d): void
{
    http_response_code($kod);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($d, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES);
    exit;
}

function greska(int $kod, string $poruka): void
{
    odgovor($kod, ['ok' => false, 'greska' => $poruka]);
}

function putanja(string $koren, string $f, string $n = ''): string
{
    if (!in_array($f, FASCIKLE, true)) {
        greska(400, 'nepoznata fascikla');
    }
    if ($n !== '' && (!preg_match('/^[A-Za-z0-9_.-]{1,200}$/', $n) || $n[0] === '.' || strpos($n, '..') !== false)) {
        greska(400, 'neispravan naziv');
    }
    $p = $koren . '/' . $f . ($n !== '' ? '/' . $n : '');
    if (is_link($p) || is_link($koren . '/' . $f)) {
        greska(400, 'veza nije dozvoljena');
    }
    return $p;
}

if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    greska(405, 'samo POST');
}
$kf = $KOREN . '/.prijem-kljuc';
$kljuc = is_file($kf) ? trim((string) file_get_contents($kf)) : '';
if (strlen($kljuc) < 24) {
    greska(503, 'prijem nije podesen');
}

$op = (string) ($_GET['op'] ?? '');
$f = (string) ($_GET['f'] ?? '');
$n = (string) ($_GET['n'] ?? '');
$n2 = (string) ($_GET['n2'] ?? '');
$od = (string) ($_GET['od'] ?? '');
$vreme = (string) ($_SERVER['HTTP_X_RAJAC_VREME'] ?? '');
$nonce = (string) ($_SERVER['HTTP_X_RAJAC_NONCE'] ?? '');
$potpis = (string) ($_SERVER['HTTP_X_RAJAC_POTPIS'] ?? '');

$telo = file_get_contents('php://input', false, null, 0, DEO_MAX + 1);
if ($telo === false) {
    $telo = '';
}
if (strlen($telo) > DEO_MAX) {
    greska(413, 'deo prevelik');
}
if (!preg_match('/^\d{9,11}$/', $vreme) || abs(time() - (int) $vreme) > ODSTUPANJE_S) {
    greska(401, 'vreme zahteva');
}
if (!preg_match('/^[0-9a-f]{32}$/', $nonce)) {
    greska(401, 'nonce');
}
$poruka = implode("\n", ['RAJAC-PRIJEM-1', $op, $f, $n, $n2, $od, $vreme, $nonce, hash('sha256', $telo)]);
if (!hash_equals(hash_hmac('sha256', $poruka, $kljuc), $potpis)) {
    greska(401, 'potpis');
}

// isti zahtev se ne prihvata dvaput
$nd = $KOREN . '/.prijem-nonce';
if (!is_dir($nd)) {
    @mkdir($nd, 0700, true);
}
$nf = $nd . '/' . $nonce;
$h = @fopen($nf, 'x');
if ($h === false) {
    greska(401, 'ponovljen zahtev');
}
fclose($h);
if (random_int(0, 40) === 0) {
    foreach (glob($nd . '/*') ?: [] as $x) {
        if (@filemtime($x) < time() - 3 * ODSTUPANJE_S) {
            @unlink($x);
        }
    }
}

