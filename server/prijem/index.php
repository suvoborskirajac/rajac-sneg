<?php
/*
 * RAJAC Snezna laboratorija: prijem podataka sa GitHub-a preko https.
 * Pravila, provera potpisa i pomocne funkcije su u prijem-osnova.php.
 */
declare(strict_types=1);

require __DIR__ . '/prijem-osnova.php';

switch ($op) {
    case 'stanje':
        foreach (FASCIKLE as $d) {
            if (!is_dir($KOREN . '/' . $d)) {
                @mkdir($KOREN . '/' . $d, 0750, true);
            }
        }
        $ok = [];
        foreach (FASCIKLE as $d) {
            $ok[$d] = is_dir($KOREN . '/' . $d) && is_writable($KOREN . '/' . $d);
        }
        odgovor(200, ['ok' => true, 'verzija' => VERZIJA, 'fascikle' => $ok, 'deo_max' => DEO_MAX,
            'slobodno_bajtova' => @disk_free_space($KOREN) ?: null]);

    case 'imena':
        $p = putanja($KOREN, $f);
        $imena = [];
        foreach (scandir($p) ?: [] as $x) {
            if ($x[0] !== '.' && is_file($p . '/' . $x) && !is_link($p . '/' . $x)) {
                $imena[] = $x;
            }
        }
        odgovor(200, ['ok' => true, 'imena' => $imena]);

    case 'hes':
        $p = putanja($KOREN, $f, $n);
        if (!is_file($p)) {
            greska(404, 'nema datoteke');
        }
        odgovor(200, ['ok' => true, 'sha256' => hash_file('sha256', $p), 'bajtova' => filesize($p)]);

    case 'citaj':
        $p = putanja($KOREN, $f, $n);
        if (!is_file($p)) {
            greska(404, 'nema datoteke');
        }
        http_response_code(200);
        header('Content-Type: application/octet-stream');
        header('Content-Length: ' . filesize($p));
        readfile($p);
        exit;

    case 'dodaj':
        $p = putanja($KOREN, $f, $n);
        if (substr($n, -5) !== '.part') {
            greska(403, 'upis samo u .part');
        }
        if (!preg_match('/^\d{1,12}$/', $od)) {
            greska(400, 'pomeraj');
        }
        clearstatcache();
        if ($od === '0') {
            $h = fopen($p, 'wb');
        } else {
            if (!is_file($p) || filesize($p) !== (int) $od) {
                greska(409, 'pomeraj se ne poklapa');
            }
            $h = fopen($p, 'ab');
        }
        if ($h === false || fwrite($h, $telo) !== strlen($telo)) {
            greska(500, 'upis nije uspeo');
        }
        fclose($h);
        clearstatcache();
        odgovor(200, ['ok' => true, 'bajtova' => filesize($p)]);

    case 'preimenuj':
        $a = putanja($KOREN, $f, $n);
        $b = putanja($KOREN, $f, $n2);
        if (!is_file($a)) {
            greska(404, 'nema datoteke');
        }
        if (in_array($f, NEPROMENLJIVE, true) && file_exists($b)) {
            greska(403, 'izvorni podaci se ne prepisuju');
        }
        if (!rename($a, $b)) {
            greska(500, 'preimenovanje nije uspelo');
        }
        odgovor(200, ['ok' => true]);

    case 'obrisi':
        $p = putanja($KOREN, $f, $n);
        if (in_array($f, NEPROMENLJIVE, true) && substr($n, -5) !== '.part') {
            greska(403, 'izvorni podaci se ne brisu');
        }
        if (is_file($p) && !unlink($p)) {
            greska(500, 'brisanje nije uspelo');
        }
        odgovor(200, ['ok' => true]);

    default:
        greska(400, 'nepoznata operacija');
}
