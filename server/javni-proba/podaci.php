<?php
// ПИО „Рајац“ — снежна лабораторија: читање јавних изведених података.
// Служи само датотеке са беле листе из приватне фасцикле javno/
// (изван public_html). Сирови растери се никада не служе.
declare(strict_types=1);

$podesavanje = __DIR__ . '/podesavanje.php';
$koren = is_file($podesavanje) ? (require $podesavanje)['javno'] ?? null : null;
if (!$koren) {
    // подразумевано: /home/<налог>/snezna-laboratorija/javno
    $koren = dirname((string)($_SERVER['DOCUMENT_ROOT'] ?? __DIR__)) . '/snezna-laboratorija/javno';
}

function odbij(int $kod, string $poruka): void {
    http_response_code($kod);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    echo json_encode(['greska' => $poruka], JSON_UNESCAPED_UNICODE);
    exit;
}

$f = (string)($_GET['f'] ?? '');
$dozvoljeno = '/\A(status\.json|index\.json|dnevni_kalendar\.csv|mesecni_pregled\.csv|sezonski_pregled\.csv'
            . '|klimatologija-sezone\.csv|sp-sezone\.csv|graf_(FSC|GFSC|poredjenje_sezona|sp_trajanje|sp_fenologija)\.png'
            . '|api-(aktuelno|atlas|klimatologija|studija|turizam|kamere|parcele|laboratorija|dijagnostika|sp)\.json'
            . '|atlas-\d{4}-\d{4}\.json'
            // називи из верзије 2.0 (задржани ради старијих датотека на одредишту)
            . '|karta-\d{4}-\d{2}-\d{2}-(FSC|GFSC)-(raw|qa1)\.png'
            . '|sloj-\d{4}-\d{2}-\d{2}-(FSC|GFSC)-(raw|qa1)\.png'
            // јединствени називи (2.1): датум, врста, осматрање, верзија, ревизија, правило
            . '|(karta|sloj)-\d{4}-\d{2}-\d{2}-(FSC|GFSC|SP)-(T\d{6}-S2[A-D]|P7D|P1Y)-V\d{3}-[0-9a-f]{8}-(raw|qa1|scd|sco|scm|qa)\.png)\z/';
if (!preg_match($dozvoljeno, $f)) {
    odbij(404, 'Непозната датотека');
}

$put = rtrim($koren, '/') . '/' . $f;
// Слојеви атласа старијих сезона: један проверени ZIP по сезони у суседној фасцикли atlas/.
if (strpos($f, 'sloj-') === 0 && !is_file($put)) {
    $g = (int)substr($f, 5, 4);
    $m = (int)substr($f, 10, 2);
    $pocetak = $m >= 9 ? $g : $g - 1;
    $zip = dirname(rtrim($koren, '/')) . '/atlas/atlas-' . $pocetak . '-' . ($pocetak + 1) . '.zip';
    if (!is_file($zip) || !is_file($zip . '.sha256') || !class_exists('ZipArchive')) {
        odbij(404, 'Слој још није постављен на сервер');
    }
    $oz = strtolower(trim(explode(' ', (string)file_get_contents($zip . '.sha256'))[0]));
    if (!hash_equals($oz, hash_file('sha256', $zip))) {
        odbij(503, 'Пакет слојева се управо ажурира; покушајте поново за минут');
    }
    $za = new ZipArchive();
    $sadrzaj = $za->open($zip, ZipArchive::RDONLY) === true ? $za->getFromName($f) : false;
    if ($sadrzaj === false || strncmp($sadrzaj, "\x89PNG", 4) !== 0) {
        odbij(404, 'Слој за овај датум не постоји');
    }
    $etag = '"' . substr($oz, 0, 16) . '-' . substr(hash('sha256', $sadrzaj), 0, 16) . '"';
    header('Content-Type: image/png');
    header('X-Content-Type-Options: nosniff');
    header('Cache-Control: public, max-age=86400');
    header('ETag: ' . $etag);
    if (($_SERVER['HTTP_IF_NONE_MATCH'] ?? '') === $etag) {
        http_response_code(304);
        exit;
    }
    header('Content-Length: ' . (string)strlen($sadrzaj));
    echo $sadrzaj;
    exit;
}
$marker = $put . '.sha256';
if (!is_file($put) || !is_file($marker)) {
    odbij(404, 'Подаци још нису постављени');
}
// Датотека се служи само ако се поклапа са својим SHA-256 маркером.
$ocekivano = strtolower(trim(explode(' ', (string)file_get_contents($marker))[0]));
if (!hash_equals($ocekivano, hash_file('sha256', $put))) {
    odbij(503, 'Датотека се управо ажурира; покушајте поново за минут');
}

$tip = [
    'json' => 'application/json; charset=utf-8',
    'csv'  => 'text/csv; charset=utf-8',
    'png'  => 'image/png',
][pathinfo($f, PATHINFO_EXTENSION)];
header('Content-Type: ' . $tip);
header('X-Content-Type-Options: nosniff');
header('Cache-Control: ' . (substr($f, -4) === '.png' && (strpos($f, 'karta-') === 0 || strpos($f, 'sloj-') === 0) ? 'public, max-age=86400' : 'public, max-age=600'));
header('ETag: "' . $ocekivano . '"');
if (($_SERVER['HTTP_IF_NONE_MATCH'] ?? '') === '"' . $ocekivano . '"') {
    http_response_code(304);
    exit;
}
if (substr($f, -4) === '.csv') {
    header('Content-Disposition: attachment; filename="rajac-sneg-' . $f . '"');
}
header('Content-Length: ' . (string)filesize($put));
readfile($put);
