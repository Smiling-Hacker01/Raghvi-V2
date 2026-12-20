package com.raghvi.assistant.navigation

import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.ui.backendstatus.BackendStatusScreen
import com.raghvi.assistant.ui.chat.ChatScreen
import com.raghvi.assistant.ui.forgotpassword.ForgotPasswordScreen
import com.raghvi.assistant.ui.integrations.IntegrationsScreen
import com.raghvi.assistant.ui.login.LoginScreen
import com.raghvi.assistant.ui.meetings.MeetingsScreen
import com.raghvi.assistant.ui.memories.MemoriesScreen
import com.raghvi.assistant.ui.privacy.PrivacyScreen
import com.raghvi.assistant.ui.register.RegisterScreen
import com.raghvi.assistant.ui.splash.SplashScreen
import com.raghvi.assistant.ui.settings.PermissionsScreen
import com.raghvi.assistant.ui.settings.SettingsScreen
import com.raghvi.assistant.ui.subscription.PaywallScreen
import com.raghvi.assistant.ui.tasks.TasksScreen
import com.raghvi.assistant.ui.today.TodayScreen
import com.raghvi.assistant.ui.welcome.WelcomeScreen
import com.raghvi.assistant.voice.wake.WakeWord

object RaghviDestinations {
    const val SPLASH = "splash"
    const val LOGIN = "login"
    const val REGISTER = "register"
    const val FORGOT_PASSWORD = "forgot_password"
    const val WELCOME = "welcome"
    const val BACKEND_STATUS = "backend_status"
    const val CHAT = "chat"
    const val MEETINGS = "meetings"
    const val MEMORIES = "memories"
    const val TASKS = "tasks"
    const val PRIVACY = "privacy"
    const val INTEGRATIONS = "integrations"
    const val PAYWALL = "paywall"
    const val TODAY = "today"
    const val SETTINGS = "settings"
    const val PERMISSIONS = "permissions"
}

@Composable
fun RaghviNavGraph(modifier: Modifier = Modifier) {
    val navController = rememberNavController()
    val context = LocalContext.current
    val mainHandler = remember { Handler(Looper.getMainLooper()) }

    ApiClient.initialize(context.applicationContext)

    DisposableEffect(navController) {
        ApiClient.onAuthenticationRequired = {
            // Signed out by the server: nothing to listen for until the user signs in again.
            WakeWord.stop(context.applicationContext)
            mainHandler.post {
                navController.navigate(RaghviDestinations.LOGIN) {
                    popUpTo(navController.graph.id) { inclusive = true }
                }
            }
        }
        onDispose {
            ApiClient.onAuthenticationRequired = null
        }
    }

    NavHost(
        navController = navController,
        startDestination = RaghviDestinations.SPLASH,
        modifier = modifier
    ) {
        composable(RaghviDestinations.SPLASH) {
            SplashScreen(
                onTimeout = {
                    val destination = if (ApiClient.tokens().hasRefreshToken()) {
                        RaghviDestinations.CHAT
                    } else {
                        RaghviDestinations.LOGIN
                    }
                    navController.navigate(destination) {
                        popUpTo(RaghviDestinations.SPLASH) { inclusive = true }
                    }
                }
            )
        }

        composable(RaghviDestinations.LOGIN) {
            LoginScreen(
                onLoginSuccess = {
                    navController.navigate(RaghviDestinations.CHAT) {
                        popUpTo(RaghviDestinations.LOGIN) { inclusive = true }
                    }
                },
                onNavigateToRegister = {
                    navController.navigate(RaghviDestinations.REGISTER)
                },
                onNavigateToForgotPassword = {
                    navController.navigate(RaghviDestinations.FORGOT_PASSWORD)
                }
            )
        }

        composable(RaghviDestinations.FORGOT_PASSWORD) {
            ForgotPasswordScreen(
                onResetComplete = { navController.popBackStack() },
                onNavigateBack = { navController.popBackStack() }
            )
        }

        composable(RaghviDestinations.REGISTER) {
            RegisterScreen(
                onRegisterSuccess = {
                    navController.navigate(RaghviDestinations.CHAT) {
                        popUpTo(RaghviDestinations.REGISTER) { inclusive = true }
                    }
                },
                onNavigateToLogin = {
                    navController.popBackStack()
                }
            )
        }

        composable(RaghviDestinations.WELCOME) {
            WelcomeScreen(
                onContinue = { navController.navigate(RaghviDestinations.CHAT) }
            )
        }

        composable(RaghviDestinations.BACKEND_STATUS) {
            BackendStatusScreen()
        }

        fun navigateToTab(destination: String) {
            navController.navigate(destination) {
                popUpTo(RaghviDestinations.CHAT) {
                    saveState = true
                }
                launchSingleTop = true
                restoreState = true
            }
        }

        fun logout() {
            // Hands-free belongs to the signed-in user; switch it off with them.
            WakeWord.setEnabled(context, false)
            WakeWord.stop(context)
            ApiClient.tokens().clearTokens()
            navController.navigate(RaghviDestinations.LOGIN) {
                popUpTo(navController.graph.id) { inclusive = true }
            }
        }

        // Tabs: Chat, Today, Memories, Settings.
        composable(RaghviDestinations.CHAT) {
            ChatScreen(
                onNavigateToTab = ::navigateToTab,
                onNavigateToPaywall = { navController.navigate(RaghviDestinations.PAYWALL) },
                onLogout = ::logout
            )
        }

        composable(RaghviDestinations.TODAY) {
            TodayScreen(
                onNavigateToTab = ::navigateToTab,
                onOpenTasks = { navController.navigate(RaghviDestinations.TASKS) },
                onOpenMeetings = { navController.navigate(RaghviDestinations.MEETINGS) },
                onOpenConnectedAccounts = { navController.navigate(RaghviDestinations.INTEGRATIONS) },
                onOpenPremium = { navController.navigate(RaghviDestinations.PAYWALL) }
            )
        }

        composable(RaghviDestinations.MEMORIES) {
            MemoriesScreen(
                onNavigateBack = { navController.popBackStack() },
                onNavigateToTab = ::navigateToTab
            )
        }

        composable(RaghviDestinations.SETTINGS) {
            SettingsScreen(
                onNavigateToTab = ::navigateToTab,
                onOpenAccount = { navController.navigate(RaghviDestinations.PRIVACY) },
                onOpenConnectedAccounts = { navController.navigate(RaghviDestinations.INTEGRATIONS) },
                onOpenPermissions = { navController.navigate(RaghviDestinations.PERMISSIONS) },
                onOpenPremium = { navController.navigate(RaghviDestinations.PAYWALL) },
                onLogout = ::logout
            )
        }

        // Screens opened from a tab: back arrow, no tab bar.
        composable(RaghviDestinations.MEETINGS) {
            MeetingsScreen(onNavigateBack = { navController.popBackStack() })
        }

        composable(RaghviDestinations.TASKS) {
            TasksScreen(onNavigateBack = { navController.popBackStack() })
        }

        composable(RaghviDestinations.PERMISSIONS) {
            PermissionsScreen(onNavigateBack = { navController.popBackStack() })
        }

        composable(RaghviDestinations.PRIVACY) {
            PrivacyScreen(
                onNavigateBack = { navController.popBackStack() },
                onNavigateToIntegrations = {
                    navController.navigate(RaghviDestinations.INTEGRATIONS)
                },
                onAccountDeleted = {
                    WakeWord.setEnabled(context, false)
                    WakeWord.stop(context)
                    navController.navigate(RaghviDestinations.LOGIN) {
                        popUpTo(navController.graph.id) { inclusive = true }
                    }
                }
            )
        }
        composable(RaghviDestinations.INTEGRATIONS) {
            IntegrationsScreen(onNavigateBack = { navController.popBackStack() })
        }

        composable(RaghviDestinations.PAYWALL) {
            PaywallScreen(onNavigateBack = { navController.popBackStack() })
        }
    }
}
