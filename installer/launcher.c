/* MathFormula.exe - tiny native launcher.
 * Starts pythonw.exe with desktop.py found next to this executable,
 * so shortcuts do not need to hardcode a Python installation path.
 * Build: gcc -O2 -mwindows -o MathFormula.exe launcher.c
 */
#include <windows.h>
#include <shlwapi.h>

static BOOL file_exists(const wchar_t *path)
{
    DWORD attr = GetFileAttributesW(path);
    return attr != INVALID_FILE_ATTRIBUTES && !(attr & FILE_ATTRIBUTE_DIRECTORY);
}

static BOOL find_pythonw(wchar_t *out, DWORD out_len)
{
    wchar_t *tail = NULL;
    wchar_t base[MAX_PATH];
    /* 1) pythonw.exe somewhere on PATH */
    if (SearchPathW(NULL, L"pythonw.exe", NULL, out_len, out, &tail) > 0)
        return TRUE;
    /* 2) per-user Python installs (312-314) */
    if (!ExpandEnvironmentStringsW(L"%LOCALAPPDATA%\\Programs\\Python", base, MAX_PATH))
        return FALSE;
    static const wchar_t *versions[] = {
        L"Python314", L"Python313", L"Python312", NULL
    };
    for (int i = 0; versions[i]; i++) {
        if (_snwprintf(out, out_len, L"%s\\%s\\pythonw.exe", base, versions[i]) < 0)
            return FALSE;
        if (file_exists(out))
            return TRUE;
    }
    return FALSE;
}

int WINAPI WinMain(HINSTANCE inst, HINSTANCE prev, LPSTR cmd, int show)
{
    (void)inst; (void)prev; (void)cmd; (void)show;

    wchar_t exe_dir[MAX_PATH];
    wchar_t script[MAX_PATH];
    wchar_t pythonw[MAX_PATH];
    wchar_t cmdline[MAX_PATH + 32];

    GetModuleFileNameW(NULL, exe_dir, MAX_PATH);
    PathRemoveFileSpecW(exe_dir);

    if (_snwprintf(script, MAX_PATH, L"%s\\desktop.py", exe_dir) < 0)
        return 1;
    if (!file_exists(script))
        return 2;
    if (!find_pythonw(pythonw, MAX_PATH))
        return 3;

    if (_snwprintf(cmdline, MAX_PATH + 31,
                   L"\"%s\" \"%s\"", pythonw, script) < 0)
        return 4;

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    if (!CreateProcessW(NULL, cmdline, NULL, NULL, FALSE,
                        CREATE_NO_WINDOW, NULL, exe_dir, &si, &pi))
        return 5;
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
