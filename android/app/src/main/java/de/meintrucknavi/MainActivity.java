package de.meintrucknavi;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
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

import org.json.JSONObject;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Locale;
import java.util.Scanner;

/** Zeigt die Navi-Seite vom PC an. */
public class MainActivity extends Activity {
    private static final String NEUESTE =
            "https://api.github.com/repos/MarvinMan98/MeinTruckNavi/releases/latest";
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

    /** Fragt GitHub nach einer neueren Version. Installiert wird erst nach Bestätigung. */
    private void updatePruefen() {
        try {
            HttpURLConnection verbindung = (HttpURLConnection) new URL(NEUESTE).openConnection();
            verbindung.setConnectTimeout(8000);
            verbindung.setReadTimeout(8000);
            try (InputStream ein = verbindung.getInputStream();
                 Scanner leser = new Scanner(ein, "UTF-8").useDelimiter("\\A")) {
                JSONObject release = new JSONObject(leser.next());
                int nummer = Integer.parseInt(release.getString("tag_name").substring(1));
                if (nummer <= BuildConfig.VERSION_CODE) return;
                String name = release.optString("name", "Version " + nummer);
                Uri apk = Uri.parse("https://github.com/MarvinMan98/MeinTruckNavi/releases/latest/download/MeinTruckNavi.apk");
                runOnUiThread(() -> {
                    if (isFinishing()) return;
                    new AlertDialog.Builder(this)
                            .setTitle("Neu: " + name)
                            .setMessage("Jetzt herunterladen? Danach die Datei antippen und installieren.")
                            .setPositiveButton("Herunterladen",
                                    (d, w) -> startActivity(new Intent(Intent.ACTION_VIEW, apk)))
                            .setNegativeButton("Später", null)
                            .show();
                });
            }
        } catch (Exception ignoriert) {
            // ohne Internet oder ohne Release: nichts tun
        }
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
