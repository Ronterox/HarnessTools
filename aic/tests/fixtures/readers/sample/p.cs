namespace App {
    public class Player {
        int hp;
        public Player() { hp = 3; }
        public void Hit(int d) { hp -= d; Log(); }
        void Log() { }
    }
}
