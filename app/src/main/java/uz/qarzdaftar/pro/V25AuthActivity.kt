package uz.qarzdaftar.pro

import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch

/**
 * Standalone V25 sign-in / owner registration screen.
 *
 * This Activity is intentionally not the launcher. It can be opened internally for
 * staging verification while the existing V24 MainActivity remains the production entry.
 */
class V25AuthActivity : AppCompatActivity() {
    private val screenScope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var repository: V25AuthRepository
    private lateinit var content: LinearLayout
    private lateinit var status: TextView
    private lateinit var actionButton: Button
    private var isRegisterMode = false
    private var pendingPhone = ""
    private var pendingPassword = ""

    private val navy = Color.rgb(8, 15, 30)
    private val panel = Color.rgb(18, 29, 49)
    private val accent = Color.rgb(34, 197, 94)
    private val muted = Color.rgb(166, 181, 203)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        repository = V25AuthRepository(applicationContext)
        render()
        screenScope.launch {
            val session = runCatching { repository.currentSession() }.getOrNull()
            if (session != null) {
                showStatus("V25 sessiya faol. Do‘kon ID: ${session.storeId}", false)
                actionButton.text = "Chiqish"
                actionButton.setOnClickListener {
                    screenScope.launch {
                        repository.signOut()
                        render()
                        showStatus("V25 sessiya yopildi.", false)
                    }
                }
            }
        }
    }

    private fun render() {
        val scroll = ScrollView(this).apply {
            isFillViewport = true
            setBackgroundColor(navy)
        }
        content = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(dp(24), dp(36), dp(24), dp(32))
        }
        scroll.addView(content)
        setContentView(scroll)

        content.addView(TextView(this).apply {
            text = "QarzFy"
            textSize = 32f
            setTextColor(Color.WHITE)
            setTypeface(Typeface.DEFAULT, Typeface.BOLD)
            gravity = Gravity.CENTER
        })
        content.addView(TextView(this).apply {
            text = "V25 ONLINE • STAGING"
            textSize = 11f
            letterSpacing = 0.12f
            setTextColor(accent)
            gravity = Gravity.CENTER
            setPadding(0, dp(6), 0, dp(26))
        })

        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(22), dp(20), dp(22))
            background = rounded(panel, 22)
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT
            )
        }
        content.addView(card)

        card.addView(TextView(this).apply {
            text = if (isRegisterMode) "Yangi hisob yarating" else "Hisobingizga kiring"
            textSize = 21f
            setTextColor(Color.WHITE)
            setTypeface(Typeface.DEFAULT, Typeface.BOLD)
        })
        card.addView(TextView(this).apply {
            text = "Telefon raqami orqali xavfsiz kirish"
            textSize = 13f
            setTextColor(muted)
            setPadding(0, dp(5), 0, dp(18))
        })

        val phone = field(card, "Telefon raqami", InputType.TYPE_CLASS_PHONE)
        val fullName = if (isRegisterMode) field(card, "Ism-familiya", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_WORDS) else null
        val storeName = if (isRegisterMode) field(card, "Do‘kon nomi", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES) else null
        val password = field(card, "Parol (kamida 10 belgi)", InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD)

        actionButton = Button(this).apply {
            text = if (isRegisterMode) "Ro‘yxatdan o‘tish" else "Kirish"
            isAllCaps = false
            setTextColor(Color.rgb(5, 20, 13))
            background = rounded(accent, 14)
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                dp(52)
            ).apply { topMargin = dp(8) }
        }
        card.addView(actionButton)

        val switch = TextView(this).apply {
            text = if (isRegisterMode) "Hisobingiz bormi? Kirish" else "Yangi foydalanuvchimisiz? Ro‘yxatdan o‘tish"
            textSize = 14f
            setTextColor(Color.rgb(134, 190, 255))
            gravity = Gravity.CENTER
            setPadding(0, dp(20), 0, dp(10))
            setOnClickListener {
                isRegisterMode = !isRegisterMode
                render()
            }
        }
        card.addView(switch)

        status = TextView(this).apply {
            textSize = 13f
            setTextColor(muted)
            gravity = Gravity.CENTER
            setPadding(dp(4), dp(16), dp(4), 0)
        }
        card.addView(status)

        actionButton.setOnClickListener {
            val cleanPhone = phone.text.toString().trim()
            val cleanPassword = password.text.toString()
            if (cleanPhone.length !in 7..24) {
                showStatus("Telefon raqamini tekshiring.", true)
                return@setOnClickListener
            }
            if (cleanPassword.isBlank()) {
                showStatus("Parolni kiriting.", true)
                return@setOnClickListener
            }
            if (isRegisterMode) {
                val name = fullName?.text?.toString()?.trim().orEmpty()
                val shop = storeName?.text?.toString()?.trim().orEmpty()
                if (name.length !in 2..160 || shop.length !in 2..160 || cleanPassword.length !in 10..128) {
                    showStatus("Ism, do‘kon nomi va 10–128 belgili parolni tekshiring.", true)
                    return@setOnClickListener
                }
                submitRegister(cleanPhone, name, shop, cleanPassword)
            } else {
                submitLogin(cleanPhone, cleanPassword)
            }
        }
    }

    private fun submitRegister(phone: String, name: String, store: String, password: String) {
        setBusy(true)
        screenScope.launch {
            try {
                val session = repository.register(phone, name, store, password)
                showStatus("Hisob yaratildi. Do‘kon ID: ${session.storeId}", false)
                actionButton.isEnabled = true
                actionButton.text = "Sessiyani yopish"
                actionButton.setOnClickListener {
                    screenScope.launch {
                        repository.signOut()
                        isRegisterMode = false
                        render()
                        showStatus("Sessiya yopildi.", false)
                    }
                }
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                showStatus(error.message ?: "Ro‘yxatdan o‘tishda xatolik.", true)
                setBusy(false)
            }
        }
    }

    private fun submitLogin(phone: String, password: String, storeId: String? = null) {
        setBusy(true)
        screenScope.launch {
            try {
                when (val result = repository.login(phone, password, storeId)) {
                    is V25AuthClient.LoginResult.Authenticated -> {
                        showStatus("Muvaffaqiyatli kirildi. Do‘kon ID: ${result.session.storeId}", false)
                        actionButton.isEnabled = true
                        actionButton.text = "Sessiyani yopish"
                        actionButton.setOnClickListener {
                            screenScope.launch {
                                repository.signOut()
                                pendingPhone = ""
                                pendingPassword = ""
                                render()
                                showStatus("Sessiya yopildi.", false)
                            }
                        }
                    }
                    is V25AuthClient.LoginResult.SelectStore -> {
                        pendingPhone = phone
                        pendingPassword = password
                        val stores = result.stores
                        if (stores.isEmpty()) {
                            showStatus("Ushbu hisob uchun faol do‘kon topilmadi.", true)
                            setBusy(false)
                        } else {
                            AlertDialog.Builder(this@V25AuthActivity)
                                .setTitle("Do‘konni tanlang")
                                .setItems(stores.map { "${it.storeName} • ${it.role}" }.toTypedArray()) { _, index ->
                                    submitLogin(pendingPhone, pendingPassword, stores[index].storeId)
                                }
                                .setOnCancelListener { setBusy(false) }
                                .show()
                        }
                    }
                }
            } catch (error: CancellationException) {
                throw error
            } catch (error: Exception) {
                showStatus(error.message ?: "Kirishda xatolik.", true)
                setBusy(false)
            }
        }
    }

    private fun field(parent: LinearLayout, hint: String, type: Int): EditText {
        val input = EditText(this).apply {
            this.hint = hint
            inputType = type
            textSize = 15f
            setTextColor(Color.WHITE)
            setHintTextColor(muted)
            isSingleLine = true
            setPadding(dp(14), 0, dp(14), 0)
            background = rounded(Color.rgb(28, 43, 65), 12)
            layoutParams = LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                dp(52)
            ).apply { bottomMargin = dp(12) }
        }
        parent.addView(input)
        return input
    }

    private fun showStatus(message: String, isError: Boolean) {
        if (::status.isInitialized) {
            status.text = message
            status.setTextColor(if (isError) Color.rgb(252, 129, 129) else accent)
        } else {
            Toast.makeText(this, message, Toast.LENGTH_LONG).show()
        }
    }

    private fun setBusy(busy: Boolean) {
        if (!::actionButton.isInitialized) return
        actionButton.isEnabled = !busy
        actionButton.text = if (busy) "Tekshirilmoqda…" else if (isRegisterMode) "Ro‘yxatdan o‘tish" else "Kirish"
    }

    private fun rounded(color: Int, radiusDp: Int): GradientDrawable =
        GradientDrawable().apply {
            setColor(color)
            cornerRadius = dp(radiusDp).toFloat()
        }

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    override fun onDestroy() {
        screenScope.cancel()
        super.onDestroy()
    }
}
