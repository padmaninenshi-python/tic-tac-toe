from flask import Flask, render_template, request, jsonify, session
from flask_socketio import SocketIO, emit, join_room, leave_room
import secrets
import random

app = Flask(__name__)
app.config['SECRET_KEY'] = secrets.token_hex(16)
socketio = SocketIO(app, cors_allowed_origins="*")

# Store game rooms
rooms = {}

class TicTacToe:
    def __init__(self):
        self.board = ['' for _ in range(9)]
        self.current_player = 'X'
        
    def make_move(self, position, player):
        if self.board[position] == '':
            self.board[position] = player
            return True
        return False
    
    def check_winner(self):
        winning_combinations = [
            [0, 1, 2], [3, 4, 5], [6, 7, 8],  # Rows
            [0, 3, 6], [1, 4, 7], [2, 5, 8],  # Columns
            [0, 4, 8], [2, 4, 6]              # Diagonals
        ]
        
        for combo in winning_combinations:
            if (self.board[combo[0]] == self.board[combo[1]] == self.board[combo[2]] != ''):
                return self.board[combo[0]], combo
        
        if '' not in self.board:
            return 'Draw', []
        
        return None, []
    
    def ai_move(self):
        # Simple AI - tries to win, block, or take center/corner
        empty_positions = [i for i, x in enumerate(self.board) if x == '']
        
        # Try to win
        for pos in empty_positions:
            self.board[pos] = 'O'
            winner, _ = self.check_winner()
            self.board[pos] = ''
            if winner == 'O':
                return pos
        
        # Try to block
        for pos in empty_positions:
            self.board[pos] = 'X'
            winner, _ = self.check_winner()
            self.board[pos] = ''
            if winner == 'X':
                return pos
        
        # Take center
        if 4 in empty_positions:
            return 4
        
        # Take corner
        corners = [0, 2, 6, 8]
        available_corners = [c for c in corners if c in empty_positions]
        if available_corners:
            return random.choice(available_corners)
        
        # Take any remaining position
        return random.choice(empty_positions)

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/create_room', methods=['POST'])
def create_room():
    room_code = secrets.token_urlsafe(6)[:6].upper()
    rooms[room_code] = {
        'game': TicTacToe(),
        'players': {},
        'sids': []  # Track socket IDs separately
    }
    return jsonify({'room_code': room_code})

@socketio.on('join')
def on_join(data):
    room = data['room']
    username = data.get('username', 'Player')
    
    if room not in rooms:
        emit('error', {'message': 'Room not found'})
        return
    
    # Check if this session is already in the room
    if request.sid in rooms[room]['sids']:
        emit('error', {'message': 'Already in room'})
        return
    
    # Check room capacity
    if len(rooms[room]['sids']) >= 2:
        emit('error', {'message': 'Room is full'})
        return
    
    join_room(room)
    
    # Add to room
    rooms[room]['sids'].append(request.sid)
    
    # Assign player symbol based on order
    if len(rooms[room]['sids']) == 1:
        symbol = 'X'
    else:
        symbol = 'O'
    
    rooms[room]['players'][request.sid] = {
        'username': username,
        'symbol': symbol
    }
    
    emit('joined', {
        'symbol': symbol,
        'username': username,
        'players': len(rooms[room]['sids'])
    })
    
    # Notify all players in room about player count
    emit('player_count', {
        'count': len(rooms[room]['sids'])
    }, room=room)
    
    # Start game if both players joined
    if len(rooms[room]['sids']) == 2:
        emit('game_start', {
            'message': 'Game starting! X goes first'
        }, room=room)

@socketio.on('move')
def on_move(data):
    room = data['room']
    position = data['position']
    
    if room not in rooms:
        return
    
    if request.sid not in rooms[room]['players']:
        emit('error', {'message': 'Not in game'})
        return
    
    game = rooms[room]['game']
    player = rooms[room]['players'][request.sid]
    
    if game.current_player != player['symbol']:
        emit('error', {'message': 'Not your turn'})
        return
    
    if game.make_move(position, player['symbol']):
        winner, winning_line = game.check_winner()
        
        if winner:
            emit('game_over', {
                'board': game.board,
                'winner': winner,
                'winning_line': winning_line
            }, room=room)
        else:
            game.current_player = 'O' if game.current_player == 'X' else 'X'
            emit('update', {
                'board': game.board,
                'current_player': game.current_player
            }, room=room)

@socketio.on('ai_move')
def on_ai_move(data):
    room = data['room']
    position = data['position']
    
    if room not in rooms:
        # Create single player room
        rooms[room] = {
            'game': TicTacToe(),
            'players': {request.sid: {'symbol': 'X'}},
            'sids': [request.sid]
        }
    
    game = rooms[room]['game']
    
    # Player move
    if game.make_move(position, 'X'):
        winner, winning_line = game.check_winner()
        
        if winner:
            emit('game_over', {
                'board': game.board,
                'winner': winner,
                'winning_line': winning_line
            })
            return
        
        # AI move
        ai_position = game.ai_move()
        game.make_move(ai_position, 'O')
        winner, winning_line = game.check_winner()
        
        if winner:
            emit('game_over', {
                'board': game.board,
                'winner': winner,
                'winning_line': winning_line
            })
        else:
            emit('update', {
                'board': game.board,
                'current_player': 'X'
            })

@socketio.on('restart')
def on_restart(data):
    room = data['room']
    
    if room in rooms:
        rooms[room]['game'] = TicTacToe()
        
        # For single player, emit only to requester
        if room.startswith('single_'):
            emit('restarted', {
                'board': rooms[room]['game'].board,
                'current_player': 'X'
            })
        else:
            # For multiplayer, emit to entire room
            emit('restarted', {
                'board': rooms[room]['game'].board,
                'current_player': 'X'
            }, room=room)

@socketio.on('leave')
def on_leave(data):
    room = data['room']
    
    if room in rooms:
        leave_room(room)
        
        if request.sid in rooms[room]['sids']:
            rooms[room]['sids'].remove(request.sid)
        
        if request.sid in rooms[room]['players']:
            del rooms[room]['players'][request.sid]
        
        if len(rooms[room]['sids']) == 0:
            del rooms[room]
        else:
            emit('player_left', {
                'message': 'Opponent left the game'
            }, room=room)

@socketio.on('disconnect')
def on_disconnect():
    # Clean up rooms when player disconnects
    for room_code, room_data in list(rooms.items()):
        if request.sid in room_data['sids']:
            room_data['sids'].remove(request.sid)
            if request.sid in room_data['players']:
                del room_data['players'][request.sid]
            
            if len(room_data['sids']) == 0:
                del rooms[room_code]
            else:
                emit('player_left', {
                    'message': 'Opponent disconnected'
                }, room=room_code)

if __name__ == '__main__':
    socketio.run(app, debug=True, host='0.0.0.0', port=5000)