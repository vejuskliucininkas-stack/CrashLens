package lt.codestore.dev;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * CodeStore Dev for Android: the owner's phone app.
 * Shows earnings, gives free licences and publishes updates to every PC copy.
 * The screens come from codestore.lt/admin, so new features appear without
 * reinstalling; the app itself checks GitHub for a newer version on start.
 */
public class MainActivity extends Activity {
    static final String HOST = "codestore.lt";
    static final String HOME = "https://" + HOST + "/admin/";
    static final String UPDATE_FEED =
            "https://github.com/vejuskliucininkas-stack/CrashLens/releases/download/phone/phone-version.json";

    private WebView web;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#06070D"));
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        setContentView(web);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setUserAgentString(s.getUserAgentString() + " CodeStoreDev/" + versionCode());

        web.addJavascriptInterface(new Bridge(), "CodeStoreApp");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest req) {
                Uri u = req.getUrl();
                if ("https".equals(u.getScheme()) && HOST.equals(u.getHost())
                        && u.getPath() != null && u.getPath().startsWith("/admin")) {
                    return false; // our own screens stay inside the app
                }
                openOutside(u.toString());
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) {
                    view.loadDataWithBaseURL(null, offlinePage(), "text/html", "utf-8", null);
                }
            }
        });

        if (state != null) {
            web.restoreState(state);
        } else {
            web.loadUrl(HOME);
        }
        checkForAppUpdate();
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }

    private int versionCode() {
        try {
            return (int) getPackageManager().getPackageInfo(getPackageName(), 0).getLongVersionCode();
        } catch (Exception e) {
            return 0;
        }
    }

    private void openOutside(String url) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (Exception ignored) {
        }
    }

    private String offlinePage() {
        return "<html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
                + "<style>body{margin:0;background:#06070d;color:#eef0ff;font-family:sans-serif;"
                + "display:flex;align-items:center;justify-content:center;height:100vh;text-align:center}"
                + "button{font:inherit;font-weight:700;padding:14px 22px;border:0;border-radius:12px;color:#06070d;"
                + "background:linear-gradient(90deg,#ff3b5c,#22e58a,#3b82ff)}p{color:#9aa0c3}</style></head>"
                + "<body><div><h2>No connection</h2><p>codestore.lt couldn't be reached.</p>"
                + "<button onclick='CodeStoreApp.retry()'>Try again</button></div></body></html>";
    }

    /** Asks GitHub whether a newer phone app exists and offers it. */
    private void checkForAppUpdate() {
        new Thread(() -> {
            try {
                JSONObject feed = new JSONObject(get(UPDATE_FEED));
                int latest = feed.optInt("versionCode", 0);
                String url = feed.optString("url", "");
                if (latest > versionCode() && url.startsWith("https://github.com/")) {
                    new Handler(Looper.getMainLooper()).post(() -> {
                        if (isFinishing()) return;
                        new AlertDialog.Builder(this)
                                .setTitle("New version of CodeStore Dev")
                                .setMessage(feed.optString("notes", "A newer version of this app is ready."))
                                .setPositiveButton("Update", (d, w) -> openOutside(url))
                                .setNegativeButton("Later", null)
                                .show();
                    });
                }
            } catch (Exception ignored) {
                // No internet or no feed yet: try again next time.
            }
        }).start();
    }

    private static String get(String address) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(address).openConnection();
        c.setConnectTimeout(8000);
        c.setReadTimeout(8000);
        c.setInstanceFollowRedirects(true);
        try (InputStream in = c.getInputStream()) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            int n;
            while ((n = in.read(buf)) > 0 && out.size() < 65536) out.write(buf, 0, n);
            return out.toString("UTF-8");
        } finally {
            c.disconnect();
        }
    }

    /** Small helpers the dashboard can call (window.CodeStoreApp). */
    class Bridge {
        @JavascriptInterface
        public void share(String text) {
            runOnUiThread(() -> {
                Intent i = new Intent(Intent.ACTION_SEND);
                i.setType("text/plain");
                i.putExtra(Intent.EXTRA_TEXT, text);
                startActivity(Intent.createChooser(i, "Send licence"));
            });
        }

        @JavascriptInterface
        public void copy(String text) {
            runOnUiThread(() -> {
                ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
                cm.setPrimaryClip(ClipData.newPlainText("CodeStore", text));
                Toast.makeText(MainActivity.this, "Copied", Toast.LENGTH_SHORT).show();
            });
        }

        @JavascriptInterface
        public int version() {
            return versionCode();
        }

        @JavascriptInterface
        public void retry() {
            runOnUiThread(() -> web.loadUrl(HOME));
        }
    }
}
