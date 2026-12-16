<?php
/*
 * Jednokratno podesavanje kljuca za prijem snegovih podataka.
 * Radi samo dok postoji ~/snezna-laboratorija/.podesavanje-otvoreno (najvise 60 minuta)
 * i dok kljuc jos nije upisan. Posle upisa se samo zatvara.
 */
declare(strict_types=1);
header('X-Robots-Tag: noindex, nofollow');
header('Cache-Control: no-store');
header('Content-Type: text/html; charset=utf-8');

$KOREN = dirname(__DIR__, 2) . '/snezna-laboratorija';
if (is_file(__DIR__ . '/podesavanje.php')) {
    require __DIR__ . '/podesavanje.php';
}
$zastavica = $KOREN . '/.podesavanje-otvoreno';
$kf = $KOREN . '/.prijem-kljuc';
$otvoreno = is_file($zastavica) && filemtime($zastavica) > time() - 3600 && !is_file($kf);
$poruka = '';

if ($otvoreno && ($_SERVER['REQUEST_METHOD'] ?? '') === 'POST') {
    $k = (string) ($_POST['kljuc'] ?? '');
    if (strlen($k) < 24 || preg_match('/\s/', $k)) {
        $poruka = 'Кључ мора имати најмање 24 знака, без размака.';
    } else {
        $h = @fopen($kf, 'x');
        if ($h !== false && fwrite($h, $k) === strlen($k)) {
            fclose($h);
            @chmod($kf, 0600);
            @unlink($zastavica);
            $otvoreno = false;
            $poruka = 'Кључ је сачуван. Подешавање је затворено.';
        } else {
            $poruka = 'Кључ није сачуван.';
        }
    }
}
?><!doctype html>
<html lang="sr"><head><meta charset="utf-8"><meta name="robots" content="noindex,nofollow">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Снежна лабораторија: кључ за пријем</title>
<style>body{font-family:system-ui,sans-serif;max-width:32rem;margin:3rem auto;padding:0 1rem;color:#1d2b36}
input,button{font-size:1rem;padding:.6rem;width:100%;box-sizing:border-box;margin:.4rem 0}button{background:#1f5f8b;color:#fff;border:0;border-radius:4px}</style>
</head><body>
<h1>Кључ за пријем снежних података</h1>
<?php if ($poruka !== ''): ?><p><strong><?= htmlspecialchars($poruka) ?></strong></p><?php endif; ?>
<?php if ($otvoreno): ?>
<form method="post" autocomplete="off">
<label for="kljuc">Тајни кључ (исти као у GitHub Secrets)</label>
<input type="password" id="kljuc" name="kljuc" minlength="24" required autocomplete="off">
<button type="submit">Сачувај кључ</button>
</form>
<?php elseif ($poruka === ''): ?><p>Подешавање је затворено.</p><?php endif; ?>
</body></html>
