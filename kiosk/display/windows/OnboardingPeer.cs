using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using Org.BouncyCastle.Crypto.Agreement.JPake;
using Org.BouncyCastle.Math;

// Dedicated local pipe worker. The UI never exposes a reusable key or a
// protocol command beyond one role-bound J-PAKE participant.
internal static class OnboardingPeer {
    const int MaxRound = 8192;
    const string ShortAlphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    const string LegacyAlphabet = "0123456789";
    static readonly Regex Context = new Regex(@"\A[0-9a-f]{64}\z");
    static readonly Regex Decimal = new Regex(@"\A(?:0|-?[1-9][0-9]{0,924})\z");

    static char[] ReadBounded(int limit) {
        char[] chars = new char[limit];
        int length = 0;
        for (;;) {
            int value = Console.In.Read();
            if (value == '\r' && Console.In.Read() == '\n') break;
            if (value == '\n') break;
            if (value < 32 || value > 126 || length == limit) {
                Array.Clear(chars, 0, chars.Length);
                throw new InvalidDataException();
            }
            chars[length++] = (char)value;
        }
        if (length == limit) return chars;
        char[] exact = new char[length];
        Array.Copy(chars, exact, length);
        Array.Clear(chars, 0, chars.Length);
        return exact;
    }

    static string Read(int limit) {
        return new string(ReadBounded(limit));
    }

    static string[] Round(string sender, int count) {
        string[] fields = Read(MaxRound).Split(',');
        if (fields.Length != count || fields[0] != sender)
            throw new InvalidDataException();
        for (int i = 1; i < fields.Length; i++)
            if (!Decimal.IsMatch(fields[i]) || (count != 2 && fields[i][0] == '-') ||
                    (count == 2 && fields[i].Length > (fields[i][0] == '-' ? 79 : 78)))
                throw new InvalidDataException();
        return fields;
    }

    static BigInteger Number(string[] fields, int index) {
        return new BigInteger(fields[index]);
    }

    static BigInteger[] Pair(string[] fields, int index) {
        return new BigInteger[] { Number(fields, index), Number(fields, index + 1) };
    }

    static void Send(params object[] entries) {
        Console.Out.WriteLine(string.Join(",", entries));
        Console.Out.Flush();
    }

    public static int Main(string[] args) {
        if (args.Length != 0) return 2;
        try {
            string role = Read(8), context = Read(64);
            if ((role != "target" && role != "approver") || !Context.IsMatch(context)) return 2;
            string remote = (role == "target" ? "approver:" : "target:") + context;
            char[] password = ReadBounded(8);
            JPakeParticipant local;
            try {
                if (password.Length != 4 && password.Length != 8) return 2;
                string allowed = password.Length == 4 ? ShortAlphabet : LegacyAlphabet;
                foreach (char symbol in password)
                    if (allowed.IndexOf(symbol) < 0) return 2;
                local = new JPakeParticipant(role + ":" + context, password, JPakePrimeOrderGroups.NIST_3072);
            } finally { Array.Clear(password, 0, password.Length); }

            var first = local.CreateRound1PayloadToSend();
            var gx1 = first.KnowledgeProofForX1;
            var gx2 = first.KnowledgeProofForX2;
            Send(first.ParticipantId, first.Gx1, first.Gx2, gx1[0], gx1[1], gx2[0], gx2[1]);
            var peerFirst = Round(remote, 7);
            local.ValidateRound1PayloadReceived(new JPakeRound1Payload(
                remote, Number(peerFirst, 1), Number(peerFirst, 2), Pair(peerFirst, 3), Pair(peerFirst, 5)));

            var second = local.CreateRound2PayloadToSend();
            var proof = second.KnowledgeProofForX2s;
            Send(second.ParticipantId, second.A, proof[0], proof[1]);
            var peerSecond = Round(remote, 4);
            local.ValidateRound2PayloadReceived(new JPakeRound2Payload(
                remote, Number(peerSecond, 1), Pair(peerSecond, 2)));

            var key = local.CalculateKeyingMaterial();
            var third = local.CreateRound3PayloadToSend(key);
            Send(third.ParticipantId, third.MacTag);
            var peerThird = Round(remote, 2);
            local.ValidateRound3PayloadReceived(new JPakeRound3Payload(remote, Number(peerThird, 1)), key);
            byte[] raw = key.ToByteArrayUnsigned();
            try { Send(Convert.ToBase64String(raw)); }
            finally { Array.Clear(raw, 0, raw.Length); }
            return 0;
        } catch { return 1; }
    }
}
