/*
 * 엇갈림 Mii 광장 후기 실행부에 한국어 조사 선택을 되살린다.
 *
 * 정발 v9의 변수 치환 함수(0x23F82C)는 치환한 값 뒤의 [Kor:Particle char="xx" ] 표시를
 * 값의 마지막 글자 받침에 따라 조사 한 글자로 바꾼다. 후기 코드의 같은 함수(일본판 0x275794)에는
 * 이 부분이 없어서, 함수가 끝나는 지점에서 완성된 문자열을 한 번 더 훑어 같은 규칙을 적용한다.
 *
 * 규칙(정발 코드와 같음)
 *  - 앞 글자가 한글 음절이면 종성 유무로 고른다. "ni"(으로)는 종성 없음·ㄹ이면 "으"를 붙이지 않는다.
 *  - 앞 글자가 숫자면 읽는 음의 받침으로 고른다(0·1·3·6·7·8은 받침 있음, "ni"는 0·3·6만).
 *  - 그 밖의 글자는 받침 없음으로 본다.
 * 정발은 치환한 값의 마지막 글자를 보지만, 여기서는 표시 바로 앞에서 다른 표시([...])와
 * 실행 중 이진 제어열(색·크기), 공백·줄바꿈·닫는 괄호를 건너뛴 첫 글자를 본다.
 * 후기판 선물 문구는 "[색 시작][BALLOON_NAME][색 끝][Kor:Particle ...]"처럼 값과 조사 사이에
 * 색 끝 제어열이 끼어 있다.
 *
 * 문자열은 COW 문자열이다: 데이터 앞 -0xC 참조 수(0=단독), -8 용량, -4 길이(UTF-16 글자 수).
 * 단독 소유일 때만 제자리에서 줄인다(조사 표시는 항상 결과보다 길다).
 */
typedef unsigned short u16;

static const u16 TAG[] = {'[','K','o','r',':','P','a','r','t','i','c','l','e'};
#define TAG_LEN 13

/* 정발 0x8D3340의 표: [받침 유무][종류] */
static const u16 TABLE[2][8] = {
    {0, 0xB294, 0xB97C, 0xAC00, 0xC640, 0, 0, 0xC57C},   /* -, 는, 를, 가, 와, -, -, 야 */
    {0, 0xC740, 0xC744, 0xC774, 0xACFC, 0xC73C, 0xC774, 0xC544}, /* -, 은, 을, 이, 과, 으, 이, 아 */
};
/* 종류 이름: none ha wo ga to ni ya san (정발 0x9736C0의 순서) */
static const char NAMES[8][5] = {"none", "ha", "wo", "ga", "to", "ni", "ya", "san"};

static int is_skippable(u16 c)
{
    return c == ' ' || c == '\r' || c == '\n' || c == 0x3000 || c == 0x300D || c == 0x300F ||
           c == '"' || c == '\'' || c == ')' || c == 0x201D || c == 0x2019 || c == 0x300B ||
           c == 0x3009 || c == 0xFF09;
}

static int particle_kind(const u16 *s, int from, int to)
{
    /* char="xx" 를 찾는다. 없으면 none(0). */
    for (int i = from; i + 6 < to; i++) {
        if (s[i] == 'c' && s[i + 1] == 'h' && s[i + 2] == 'a' && s[i + 3] == 'r' &&
            s[i + 4] == '=' && s[i + 5] == '"') {
            int start = i + 6, end = start;
            while (end < to && s[end] != '"')
                end++;
            for (int k = 0; k < 8; k++) {
                int n = 0;
                while (NAMES[k][n])
                    n++;
                if (n != end - start)
                    continue;
                int same = 1;
                for (int m = 0; m < n; m++)
                    if (s[start + m] != (u16)NAMES[k][m])
                        same = 0;
                if (same)
                    return k;
            }
            return 0;
        }
    }
    return 0;
}

static int has_final(u16 c, int kind)
{
    if (c >= 0xAC00 && c <= 0xD7A3) {
        unsigned jong = c - 0xAC00;      /* 나눗셈 도우미 없이 % 28 */
        while (jong >= 28 * 64)
            jong -= 28 * 64;
        while (jong >= 28)
            jong -= 28;
        if (kind == 5)
            return !(jong == 0 || jong == 8);
        return jong != 0;
    }
    if (c >= '0' && c <= '9') {
        unsigned mask = kind == 5 ? 0x49 : 0x1CB;
        return (mask >> (c - '0')) & 1;
    }
    return 0;
}

/*
 * 실행 중의 메시지에서 [System:Color ...] 같은 시스템 표시는 글자가 아니라 5칸짜리 이진 제어열로
 * 바뀌어 있다: 제어 부호 하나(U+0001 색, U+0003 크기 등) 뒤에 0xFF00|바이트 꼴 값 4칸.
 * 예) 빨강 시작 = 0001 FFFF FF4B FF4B FFFF, 색 끝 = 0001 FF0E FF73 FF5E FFFF.
 * s[end]가 그런 제어열의 마지막 칸이면 참.
 */
static int is_control_tail(const u16 *s, int end)
{
    if (end < 4)
        return 0;
    u16 c = s[end - 4];
    if (c == 0 || c >= 0x20 || c == '\r' || c == '\n')
        return 0;
    for (int k = end - 3; k <= end; k++)
        if (s[k] < 0xFF00)
            return 0;
    return 1;
}

static u16 previous_char(const u16 *s, int pos)
{
    int p = pos - 1;
    while (p >= 0) {
        u16 c = s[p];
        if (is_control_tail(s, p)) {
            p -= 5;
            continue;
        }
        if (c < 0x20) {
            p--;
            continue;
        }
        if (c == ']') {
            while (p >= 0 && s[p] != '[')
                p--;
            p--;
            continue;
        }
        if (is_skippable(c)) {
            p--;
            continue;
        }
        return c;
    }
    return 0;
}

void plaza_fix_particles(void *self)
{
    u16 *s = *(u16 **)((char *)self + 8);
    int *head = (int *)s;
    if (!s || head[-3] != 0)
        return;
    int len = head[-1];
    int i = 0;
    while (i + TAG_LEN <= len) {
        int match = 1;
        for (int k = 0; k < TAG_LEN; k++)
            if (s[i + k] != TAG[k]) {
                match = 0;
                break;
            }
        if (!match) {
            i++;
            continue;
        }
        int close = i + TAG_LEN;
        while (close < len && s[close] != ']')
            close++;
        if (close >= len)
            break;
        int kind = particle_kind(s, i + TAG_LEN, close);
        u16 out = TABLE[has_final(previous_char(s, i), kind)][kind];
        int keep = out ? 1 : 0;
        if (out)
            s[i] = out;
        int from = close + 1, to = i + keep;
        for (int k = 0; from + k <= len; k++)   /* 끝의 0까지 옮긴다 */
            s[to + k] = s[from + k];
        len -= from - to;
        i = to;
    }
    head[-1] = len;
}
