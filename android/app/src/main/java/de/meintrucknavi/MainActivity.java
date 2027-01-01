package de.meintrucknavi;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.PendingIntent;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInstaller;
import android.os.Build;
import android.net.Uri;
import android.os.Bundle;
import android.speech.tts.TextToSpeech;
import android.view.View;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Locale;
import java.util.Scanner;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Zeigt die Navi-Seite vom PC an. */
public class MainActivity extends Activity {
    private static final String NEUESTE =
            "https://api.github.com/repos/MarvinMan98/MeinTruckNavi/releases/latest";
    private static final String APK =
            "https://github.com/MarvinMan98/MeinTruckNavi/releases/latest/download/MeinTruckNavi.apk";
    private static final String INSTALLIERT = "de.meintrucknavi.INSTALLIERT";
    private WebView web;
    private SharedPreferences merker;
    private TextToSpeech stimme;
    private AlertDialog dialog;

    @Override
    protected void onCreate(Bundle zustand) {
        super.onCreate(zustand);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        merker = getSharedPreferences("navi", MODE_PRIVATE);
        stimme = new TextToSpeech(this, status -> {
            if (status == TextToSpeech.SUCCESS) stimme.setLanguage(Locale.GERMANY);
        });

        web = new WebView(this);
        WebSettings einstellungen = web.getSettings();
        einstellungen.setJavaScriptEnabled(true);
        einstellungen.setDomStorageEnabled(true);
        web.addJavascriptInterface(new Sprache(), "AndroidSprache");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest anfrage) {
                // nur die Seite vom eigenen PC, nichts anderes
                return !anfrage.getUrl().toString().startsWith("http://" + adresse() + "/");
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest anfrage, WebResourceError fehler) {
                if (anfrage.isForMainFrame())
                    adresseFragen("PC nicht erreichbar. Läuft das Programm am PC, und ist das Handy im selben WLAN?");
            }
        });
        setContentView(web);

        if (adresse().isEmpty()) adresseFragen("Adresse aus dem Fenster am PC eintippen.");
        else laden();
        new Thread(this::updatePruefen).start();
    }

    private String adresse() {
        return merker.getString("adresse", "");
    }

    private void laden() {
        web.loadUrl("http://" + adresse() + "/");
    }

    private void adresseFragen(String hinweis) {
        if (isFinishing() || (dialog != null && dialog.isShowing())) return;
        EditText feld = new EditText(this);
        feld.setSingleLine();
        feld.setHint("192.168.178.20:8000");
        feld.setText(adresse());
        dialog = new AlertDialog.Builder(this)
                .setTitle("Adresse des PCs")
                .setMessage(hinweis)
                .setView(feld)
                .setPositiveButton("Verbinden", (d, w) -> {
                    String a = feld.getText().toString().trim().replaceFirst("^https?://", "").replaceAll("/.*$", "");
                    if (!a.isEmpty() && !a.contains(":")) a += ":8000";
                    merker.edit().putString("adresse", a).apply();
                    laden();
                })
                .setNegativeButton("Schließen", null)
                .show();
    }

    @Override
    public void onBackPressed() {
        new AlertDialog.Builder(this)
                .setItems(new String[]{"Neu laden", "Adresse ändern", "App beenden"}, (d, wahl) -> {
                    if (wahl == 0) laden();
                    else if (wahl == 1) adresseFragen("Adresse aus dem Fenster am PC eintippen.");
                    else finish();
                }).show();
    }

    @Override
    public void onWindowFocusChanged(boolean aktiv) {
        super.onWindowFocusChanged(aktiv);
        if (aktiv) getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN
                | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
    }

    /** Fragt GitHub nach einer neueren App. Installiert wird erst nach Bestätigung. */
    private void updatePruefen() {
        try {
            HttpURLConnection verbindung = (HttpURLConnection) new URL(NEUESTE).openConnection();
            verbindung.setConnectTimeout(8000);
            verbindung.setReadTimeout(8000);
            try (InputStream ein = verbindung.getInputStream();
                 Scanner leser = new Scanner(ein, "UTF-8").useDelimiter("\\A")) {
                JSONObject release = new JSONObject(leser.next());
                // Die meisten Updates betreffen nur den PC. Gefragt wird nur,
                // wenn sich an der App selbst etwas geändert hat.
                Matcher stand = Pattern.compile("app-stand: (\\d+)").matcher(release.optString("body"));
                if (!stand.find() || Integer.parseInt(stand.group(1)) <= BuildConfig.APP_STAND) return;
                String name = release.optString("name", "neue Version");
                runOnUiThread(() -> {
                    if (isFinishing()) return;
                    new AlertDialog.Builder(this)
                            .setTitle("Neue App: " + name)
                            .setMessage("Jetzt installieren?")
                            .setPositiveButton("Installieren", (d, w) -> {
                                Toast.makeText(this, "Wird geladen …", Toast.LENGTH_LONG).show();
                                new Thread(this::installieren).start();
                            })
                            .setNegativeButton("Später", null)
                            .show();
                });
            }
        } catch (Exception ignoriert) {
            // ohne Internet oder ohne Release: nichts tun
        }
    }

    /** Lädt die APK und übergibt sie direkt an Android. */
    private void installieren() {
        PackageInstaller installer = getPackageManager().getPackageInstaller();
        try {
            int nummer = installer.createSession(new PackageInstaller.SessionParams(
                    PackageInstaller.SessionParams.MODE_FULL_INSTALL));
            try (PackageInstaller.Session sitzung = installer.openSession(nummer)) {
                HttpURLConnection verbindung = (HttpURLConnection) new URL(APK).openConnection();
                verbindung.setConnectTimeout(15000);
                verbindung.setReadTimeout(30000);
                try (InputStream ein = verbindung.getInputStream();
                     OutputStream aus = sitzung.openWrite("navi.apk", 0, -1)) {
                    byte[] stueck = new byte[65536];
                    for (int n; (n = ein.read(stueck)) > 0; ) aus.write(stueck, 0, n);
                    sitzung.fsync(aus);
                }
                Intent antwort = new Intent(this, MainActivity.class).setAction(INSTALLIERT);
                int art = PendingIntent.FLAG_UPDATE_CURRENT
                        | (Build.VERSION.SDK_INT >= 31 ? PendingIntent.FLAG_MUTABLE : 0);
                sitzung.commit(PendingIntent.getActivity(this, nummer, antwort, art).getIntentSender());
            }
        } catch (Exception fehler) {
            runOnUiThread(this::imBrowserLaden);
        }
    }

    /** Android meldet hier, wie es mit der Installation weitergeht. */
    @Override
    protected void onNewIntent(Intent meldung) {
        super.onNewIntent(meldung);
        if (!INSTALLIERT.equals(meldung.getAction())) return;
        int status = meldung.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
        if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
            Intent bestaetigen = meldung.getParcelableExtra(Intent.EXTRA_INTENT);
            if (bestaetigen != null) startActivity(bestaetigen);
        } else if (status != PackageInstaller.STATUS_SUCCESS
                && status != PackageInstaller.STATUS_FAILURE_ABORTED) {
            imBrowserLaden();
        }
    }

    /** Ersatzweg, falls die Installation aus der App nicht klappt. */
    private void imBrowserLaden() {
        if (isFinishing()) return;
        new AlertDialog.Builder(this)
                .setMessage("Das Installieren hat nicht geklappt. Im Browser herunterladen?")
                .setPositiveButton("Herunterladen",
                        (d, w) -> startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(APK))))
                .setNegativeButton("Abbrechen", null)
                .show();
    }

    @Override
    protected void onDestroy() {
        stimme.shutdown();
        web.destroy();
        super.onDestroy();
    }

    private class Sprache {
        @JavascriptInterface
        public void sprich(String text) {
            stimme.speak(text, TextToSpeech.QUEUE_FLUSH, null, "navi");
        }
    }
}
